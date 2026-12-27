"""Offline tests using private, synthetic trees only."""
import importlib.util
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

script = Path(__file__).resolve().parents[1] / "skills/github-safe-sync/scripts/sync.py"
spec = importlib.util.spec_from_file_location("public_sync", script)
sync = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", list(sys.path)):
    spec.loader.exec_module(sync)


class Sync(TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        (self.root / "web").mkdir()
        self.file = self.root / "web/app.js"
        self.file.write_bytes(b"new")
        self.base = dict(repo="example/demo", local={}, public={})
        self.snapshot = dict(
            ready=1, blocked=[], changes=[], repo="example/demo", head="a" * 40, ticket="t"
        )

    def test_exclusions_and_leak_detection(self):
        for name in [
            "../web/app.js",
            "mobile/app.js",
            "scripts/legacy/net.ps1",
            "data/user.db",
            "docs/P0.md",
            "docs/手机安装.md",
            "web/.env",
            "web/private/test.js",
            "web/token.js",
            "web/key.pem",
            "web/../test.py",
            "skills/file.dpapi",
            "cache/browser.txt",
        ]:
            self.assertFalse(sync.allowed(name), name)
        for secret in [
            "sk-" + "a" * 30,
            "github_pat_" + "b" * 22,
            "api_key=" + "x" * 18,
            "192." + "168.11.1",
            "abc" + "@test.invalid",
        ]:
            self.file.write_text(secret)
            report, body = sync.compare(self.root, {"web/app.js"}, self.base, {})
            self.assertTrue(report["blocked"])
            self.assertNotIn(secret, str(report))
            self.assertEqual(body, {})
            self.assertFalse(sync.approved(dict(report, ready=1)))

    def test_curated_and_conflicts(self):
        p = "web/app.js"
        self.base["local"][p] = sync.oid(b"old")
        self.base["public"][p] = sync.oid(b"approved")
        with patch.object(sync, "git", return_value=b""):
            report, body = sync.compare(self.root, {p}, self.base, self.base["public"])
        self.assertEqual(report["changes"][0]["kind"], "curated")
        self.assertFalse(body)
        report, body = sync.compare(self.root, {p}, self.base, {p: sync.oid(b"outsider")})
        self.assertEqual(report["changes"][0]["kind"], "conflict")
        self.assertFalse(body)
        report, body = sync.compare(self.root, set(), self.base, self.base["public"])
        self.assertEqual(report["changes"][0]["kind"], "delete")
        self.assertFalse(body)

    def test_crlf_and_remote_only(self):
        p = "web/app.js"
        self.base["local"][p] = sync.oid(b"old\n")
        self.base["public"][p] = sync.oid(b"old\r\n")
        meta = self.base["local"][p].encode() + b" blob 4\n"
        with patch.object(sync, "git", side_effect=[meta, meta + b"old\n\n"]):
            report, body = sync.compare(self.root, {p}, self.base, self.base["public"])
        self.assertEqual(report["changes"][0]["kind"], "update")
        self.assertEqual(body[p], b"new")
        self.file.write_bytes(b"old\r\n")
        report, body = sync.compare(self.root, {p}, self.base, {p: sync.oid(b"other")})
        self.assertFalse(body)
        self.assertEqual(report["changes"][0]["kind"], "remote")

    def test_prepare_verify_and_tamper(self):
        p = "web/app.js"
        with self.assertRaisesRegex(sync.SyncError, "stale"):
            sync.prepare(self.root, self.snapshot, {p: b"new"}, "old")
        result = sync.prepare(self.root, self.snapshot, {p: b"new"}, "t")
        with self.assertRaisesRegex(sync.SyncError, "stale"):
            sync.verify(self.root, self.base, "other", {}, preflight=True)
        self.assertEqual(sync.verify(self.root, self.base, "other", {})["remaining"], [p])
        self.assertFalse(self.base["public"])
        self.assertTrue(
            sync.verify(self.root, self.base, "other", {p: sync.oid(b"new")})["verified"]
        )
        self.assertEqual(self.base["local"], {p: sync.oid(b"new")})
        package = Path(result["package"])
        (package / "files" / p).write_bytes(b"tampered")
        with self.assertRaisesRegex(sync.SyncError, "tampered"):
            sync.verify(self.root, self.base, "other", {})
        (package / "manifest.json").write_text("{}")
        with self.assertRaisesRegex(sync.SyncError, "tampered"):
            sync.verify(self.root, self.base, "other", {})

    def test_cache_cannot_authorize_upload(self):
        cache = self.root / "public.git"
        cache.mkdir()
        (cache / "HEAD").touch()
        sync.dump(
            self.root / "remote.json",
            dict(repo="example/demo", head="f" * 40, checked=sync.time.time()),
        )
        with patch.object(sync, "tree", return_value={}), patch.object(
            sync, "git", side_effect=sync.SyncError("remote")
        ) as cmd:
            meta = {}
            sync.remote_tree("example/demo", self.root, preview=meta)
            self.assertIn("cacheSeconds", meta)
            cmd.assert_not_called()
            with self.assertRaisesRegex(sync.SyncError, "remote"):
                sync.remote_tree("example/demo", self.root)
            with patch.object(sync.time, "time", return_value=sync.time.time() + 61):
                with self.assertRaisesRegex(sync.SyncError, "remote"):
                    sync.remote_tree("example/demo", self.root, preview={})

    def test_git_publication_to_local_bare_only(self):
        # The private working tree and the public history have no common parent.
        origin = self.root / "origin.git"
        folder = self.root / "state"
        folder.mkdir()
        origin.mkdir()
        run = sync.subprocess.run
        repo = self.base["repo"]
        url = sync.public_url(repo)
        pushes = []

        def local_git(command, **kwargs):
            command = list(command)
            self.assertEqual(command[0], "git")
            if "push" in command:
                pushes.append(command)
                self.assertIn("--no-follow-tags", command)
                self.assertFalse(any(x.startswith(("--force", "+")) for x in command))
                self.assertTrue(command[-1].endswith(":refs/heads/main"))
            if url in command:
                command[command.index(url)] = origin.as_uri()
            self.assertFalse(any("https://" in x for x in command))
            command[1:1] = ["-c", "protocol.file.allow=always"]
            return run(command, **kwargs)

        with patch.object(sync.subprocess, "run", side_effect=local_git), patch.object(
            sync, "profile_dir", return_value=folder
        ):
            sync.git(self.root, "init", "-q")
            (self.root / "private.txt").write_bytes(b"local only")
            (self.root / "docs").mkdir()
            (self.root / "docs/说明.md").write_bytes(b"notes\r\n")
            sync.git(self.root, "add", "--", "web/app.js", "docs/说明.md", "private.txt")
            sync.git(
                self.root,
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@localhost",
                "commit",
                "-qm",
                "private",
            )
            private = sync.git(self.root, "rev-parse", "HEAD")
            sync.git(origin, "init", "--bare", "-q")
            initial = sync.git(origin, "mktree", data=b"").decode().strip()
            first = (
                sync.git(
                    origin,
                    "-c",
                    "user.name=test",
                    "-c",
                    "user.email=test@localhost",
                    "commit-tree",
                    initial,
                    "-m",
                    "public",
                )
                .decode()
                .strip()
            )
            sync.git(origin, "update-ref", "refs/heads/main", first)
            head = sync.public_commit(
                origin, first, {}, {"web/app.js": b"old", "README.md": b"curated"}, repo
            )
            sync.git(origin, "update-ref", "refs/heads/main", head)
            sync.dump(
                folder / "profile.json",
                dict(
                    repo=repo,
                    root=str(self.root),
                    local={"web/app.js": sync.oid(b"old")},
                    public=sync.tree(origin, head),
                    base=head,
                ),
            )
            plan = sync.execute(self.root, "plan")
            self.assertEqual(plan["count"], 2)
            self.assertEqual(sync.execute(self.root, "check")["ticket"], plan["ticket"])
            params = dict(
                repo=repo, package_id=Path(plan["package"]).name, confirmation=plan["ticket"]
            )
            with self.assertRaisesRegex(sync.SyncError, "confirmation"):
                sync.execute(self.root, "publish", **dict(params, package_id="wrong"))
            self.file.write_bytes(b"edited")
            with self.assertRaisesRegex(sync.SyncError, "stale"):
                sync.execute(self.root, "publish", **params)
            self.file.write_bytes(b"new")
            self.assertFalse(pushes)
            result = sync.execute(self.root, "publish", **params)
            self.assertTrue(result["verified"])
            self.assertEqual(
                sync.git(origin, "rev-parse", "refs/heads/main^").decode().strip(), head
            )
            self.assertEqual(
                sync.tree(origin, result["head"]),
                {
                    "README.md": sync.oid(b"curated"),
                    "web/app.js": sync.oid(b"new"),
                    "docs/说明.md": sync.oid(b"notes\r\n"),
                },
            )
            self.assertEqual(sync.git(self.root, "rev-parse", "HEAD"), private)
            self.assertTrue(sync.execute(self.root, "publish", **params)["verified"])
            self.assertEqual(len(pushes), 1)
