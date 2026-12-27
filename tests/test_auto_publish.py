"""Offline checks for the opt-in hook. No network or real profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import importlib.util
import sys

script = Path(__file__).resolve().parents[1] / "skills/github-safe-sync/scripts/auto.py"
spec = importlib.util.spec_from_file_location("auto_release", script)
auto = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", list(sys.path)):
    spec.loader.exec_module(auto)
sync = auto.sync


class AutoPublish(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "local"
        self.folder.mkdir()
        self.config = dict(
            root=str(self.root), repo="example/demo", enabled=True, python=sys.executable
        )
        self.profile = dict(self.config, base="a" * 40, local={}, public={})
        sync.dump(self.folder / "auto.json", self.config)
        self.content = {"web/app.js": b"demo"}
        self.summary = dict(
            head=self.profile["base"],
            repo=self.config["repo"],
            ticket="t",
            ready=1,
            blocked=[],
            changes=[dict(kind="add", path="web/app.js")],
        )
        self.revision = self.mock(auto, "revision", "d" * 40)
        self.remote = self.mock(sync, "remote_tree", (self.profile["base"], {}))
        self.snapshot = self.mock(sync, "snapshot", (self.summary, self.content))
        self.tree = self.mock(sync, "tree", {"web/app.js": sync.oid(b"demo")})
        self.tests = self.mock(auto, "checks", ["mock"])
        self.execute = self.mock(sync, "execute", dict(head="e" * 40, count=1, verified=True))

    def mock(self, obj, attr, result):
        mocked = patch.object(obj, attr, return_value=result)
        self.addCleanup(mocked.stop)
        return mocked.start()

    def release(self):
        return auto.release(self.root, self.folder, self.profile, self.config)

    def test_reviewed_batch(self):
        self.assertEqual(self.release()["state"], "published")
        self.tests.assert_called_once()
        self.assertEqual(self.execute.call_count, 1)
        self.assertEqual(self.execute.call_args.args[1], "publish")
        self.assertEqual(self.execute.call_args.kwargs["repo"], self.config["repo"])
        self.assertEqual(self.execute.call_args.kwargs["confirmation"], self.summary["ticket"])
        self.assertEqual(
            self.execute.call_args.kwargs["package_id"], sync.latest(self.folder)[0].name
        )

    def test_noop_and_sensitive(self):
        self.summary["ready"] = 0
        self.assertEqual(self.release()["state"], "unchanged")
        self.summary["blocked"].append(dict(path="web/app.js", reason="mock"))
        with self.assertRaisesRegex(auto.Error, "blocked"):
            self.release()
        self.execute.assert_not_called()

    def test_remote_and_local_change(self):
        self.remote.return_value = ("b" * 40, {})
        with self.assertRaisesRegex(auto.Error, "remote_changed"):
            self.release()
        self.assertFalse((self.folder / "latest.json").exists())
        self.remote.return_value = (self.profile["base"], {})
        self.revision.side_effect = ["c" * 40, "d" * 40]
        with self.assertRaisesRegex(auto.Error, "stale"):
            self.release()
        self.execute.assert_not_called()

    def test_uncommitted_or_failed_checks(self):
        self.tree.return_value = {}
        with self.assertRaisesRegex(auto.Error, "not_committed"):
            self.release()
        self.tree.return_value = {"web/app.js": sync.oid(b"demo")}
        self.tests.side_effect = auto.Error("test_failed")
        with self.assertRaisesRegex(auto.Error, "test_failed"):
            self.release()
        self.execute.assert_not_called()

    def test_target_and_disable(self):
        with self.assertRaisesRegex(auto.Error, "profile"):
            auto.release(
                self.root, self.folder, self.profile, dict(self.config, repo="other/public")
            )
        self.tests.side_effect = lambda *args: sync.dump(
            self.folder / "auto.json", dict(enabled=False)
        )
        with self.assertRaisesRegex(auto.Error, "stale"):
            self.release()
        self.execute.assert_not_called()


class BranchGuard(TestCase):
    def test_wrong_branch_or_dirty(self):
        with TemporaryDirectory() as tmp:
            with patch.object(sync, "git", return_value=b"refs/heads/dev"):
                with self.assertRaisesRegex(auto.Error, "branch"):
                    auto.revision(Path(tmp))
            with patch.object(sync, "git", side_effect=[b"refs/heads/main", b"M web/app.js"]):
                with self.assertRaisesRegex(auto.Error, "dirty"):
                    auto.revision(Path(tmp))
