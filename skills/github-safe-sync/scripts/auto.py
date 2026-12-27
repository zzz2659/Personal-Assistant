"""Opt-in post-commit publishing for a single configured Windows project."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync

Error = sync.SyncError


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def hook_text(repo):
    script = shlex.quote(Path(__file__).resolve().as_posix())
    return (
        "#!/bin/sh\n# github-safe-sync: local main only\n"
        'test "$PA_SKIP_PUBLISH" = 1 && exit 0\n'
        'test "$(git symbolic-ref -q HEAD)" = refs/heads/main || exit 0\n'
        f"exec ./engine/Scripts/python.exe -I -B -X utf8 {script} run --repo {shlex.quote(repo)}\n"
    )


def enable(root, folder, repo, python):
    if (
        not sync.REPO.fullmatch(repo)
        or not python
        or not Path(python).is_absolute()
        or not Path(python).is_file()
    ):
        raise Error("configuration")
    if not (root / "engine/Scripts/python.exe").is_file():
        raise Error("configuration")
    path = root / ".git/hooks/post-commit"
    actual = (
        subprocess.check_output(
            ["git", "rev-parse", "--git-path", "hooks"], cwd=root, stderr=subprocess.DEVNULL
        )
        .decode()
        .strip()
    )
    if (root / actual).resolve() != path.parent.resolve() or not (root / ".git").is_dir():
        raise Error("custom_hooks")
    content = hook_text(repo)
    if path.is_symlink() or (path.exists() and path.read_text(encoding="utf8") != content):
        raise Error("hook_exists")
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        with path.open("x", encoding="utf8", newline="\n") as handle:
            handle.write(content)
        path.chmod(0o755)
    sync.dump(folder / "auto.json", dict(enabled=True, root=str(root), repo=repo, python=python))
    return dict(enabled=True, repo=repo)


@contextmanager
def locked(folder):
    import msvcrt

    with (folder / "auto.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Error("busy") from None
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def revision(root):
    if sync.git(root, "symbolic-ref", "-q", "HEAD").strip() != b"refs/heads/main":
        raise Error("branch")
    if any(
        (root / ".git" / name).exists()
        for name in (
            "rebase-merge",
            "rebase-apply",
            "sequencer",
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
        )
    ):
        raise Error("operation")
    if sync.git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise Error("dirty")
    return sync.git(root, "rev-parse", "--verify", "HEAD").decode().strip()


def checks(root, files, python):
    tests = []
    if any(not p.lower().endswith((".md", ".txt")) for p in files):
        tests.append((root / "engine/Scripts/python.exe", "scripts/test_p0.py"))
    if any(p.startswith("web/") or p.endswith("smoke.py") for p in files):
        tests.extend((python, script) for script in ("tests/web_smoke.py", "tests/career_smoke.py"))
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("GIT_", "GCM_", "PA_UI_SHOTS"))
    }
    env["PA_SKIP_PUBLISH"] = "1"
    for exe, script in tests:
        try:
            subprocess.run(
                [exe, "-I", "-B", "-X", "utf8", script],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=150,
                check=True,
            )
        except (subprocess.SubprocessError, OSError):
            raise Error("test_failed:" + script) from None
    return [script for _, script in tests]


def release(root, folder, profile, config):
    repo = config["repo"]
    if profile["repo"] != repo or config["root"] != str(root) or profile["root"] != str(root):
        raise Error("profile")
    local = revision(root)
    head, remote = sync.remote_tree(repo, folder)
    if head != profile["base"]:
        raise Error("remote_changed")
    plan, content = sync.snapshot(root, profile, head, remote)
    if plan["blocked"] or any(c["kind"] in ("conflict", "remote") for c in plan["changes"]):
        raise Error("blocked")
    skipped = sum(c["kind"] in ("curated", "delete") for c in plan["changes"])
    if not plan["ready"]:
        return dict(state="unchanged", local=local, head=plan["head"], skipped=skipped, count=0)
    plan = sync.prepare(folder, plan, content, plan["ticket"])
    package, manifest = sync.latest(folder)
    if str(package) != plan["package"] or manifest["ticket"] != plan["ticket"]:
        raise Error("stale")
    committed = sync.tree(root, local)
    if any(committed.get(p) != sha for p, sha in manifest["files"].items()):
        raise Error("not_committed")
    tests = checks(root, manifest["files"], config["python"])
    if revision(root) != local or load(folder / "auto.json") != config:
        raise Error("stale")
    result = sync.execute(
        root, "publish", repo=repo, package_id=package.name, confirmation=plan["ticket"]
    )
    if not result["verified"]:
        raise Error("push_unverified")
    return dict(
        state="published",
        local=local,
        head=result["head"],
        count=result["count"],
        tests=tests,
        skipped=skipped,
    )


def dispatch(root, args):
    folder = sync.profile_dir(root)
    config_path = folder / "auto.json"
    status_path = folder / "auto-status.json"
    config = load(config_path) if config_path.exists() else {}
    if args.action == "status":
        return dict(
            enabled=config.get("enabled", False),
            repo=config.get("repo"),
            last=load(status_path) if status_path.exists() else None,
        )
    if args.action == "disable":
        if config:
            sync.dump(config_path, dict(config, enabled=False))
        return dict(enabled=False)
    if args.action == "run" and (not config.get("enabled") or os.getenv("PA_SKIP_PUBLISH") == "1"):
        return dict(state="skipped")
    profile = load(folder / "profile.json")
    if profile["root"] != str(root) or profile["repo"] != args.repo:
        raise Error("profile")
    if args.action == "enable":
        return enable(root, folder, args.repo, args.test_python)
    with locked(folder):
        try:
            result = release(root, folder, profile, config)
        except Exception as exc:
            result = dict(state="stopped", error=str(exc) if isinstance(exc, Error) else "local")
        result.update(repo=args.repo, at=datetime.now(timezone.utc).isoformat())
        sync.dump(status_path, result)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["enable", "disable", "status", "run"])
    parser.add_argument("--repo")
    parser.add_argument("--test-python")
    try:
        output = dispatch(Path.cwd().resolve(), parser.parse_args())
    except Exception as exc:
        output = {"error": str(exc) if isinstance(exc, Error) else "local"}
    print(json.dumps(output, ensure_ascii=False))
    sys.exit(int("error" in output))
