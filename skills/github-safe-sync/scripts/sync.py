"""Compare independent local and public snapshots. Only publish an approved public-only commit."""
import io, time, argparse, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from policy import allowed, findings, MAX_FILE, ROOTS

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
OID = re.compile(r"[0-9a-f]{40}")


class SyncError(Exception):
    pass


def oid(raw):
    return hashlib.sha1(
        b"blob " + str(len(raw)).encode() + b"\0" + raw, usedforsecurity=False
    ).hexdigest()


def git(directory, *args, remote=False, data=None, index=None, publish=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "GCM_"))}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GCM_INTERACTIVE="Never",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_OPTIONAL_LOCKS="0",
    )
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    cmd = [
        "git",
        "-c",
        "credential.helper=",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.fsmonitor=false",
        "-c",
        "http.followRedirects=false",
        "-c",
        "protocol.allow=never",
        "-c",
        "protocol.https.allow=always",
        *(
            ["-c", "credential.helper=manager", "-c", "credential.interactive=never"]
            if publish
            else []
        ),
        "-C",
        str(directory),
        *args,
    ]
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            stdin=subprocess.DEVNULL if data is None else None,
            input=data,
            env=env,
            timeout=35 if remote else 12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if p.returncode:
            if publish:
                if any(
                    x in p.stderr.lower()
                    for x in (
                        b"authentication failed",
                        b"could not read username",
                        b"cannot prompt",
                        b"terminal prompts disabled",
                        b"permission to",
                        b"403",
                    )
                ):
                    raise SyncError("login_or_permission")
                raise SyncError("push_unverified")
            raise SyncError("remote" if remote else "git")
        return p.stdout
    except (OSError, subprocess.TimeoutExpired):
        if publish:
            raise SyncError("push_unverified") from None
        raise SyncError("remote" if remote else "git") from None


def tree(directory, rev):
    result = {}
    for row in git(directory, "ls-tree", "-rz", rev).split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, kind, sha = meta.decode().split()
        result[path.decode()] = sha if mode == "100644" else "special:" + sha
    return result


def public_url(repo):
    if not REPO.fullmatch(repo):
        raise SyncError("profile")
    return "https://github.com/" + repo + ".git"


def remote_tree(repo, folder, *, preview=None, fetch=False):
    """Reuse public objects only. A short-lived ref is allowed for previews alone."""
    url = public_url(repo)
    cache = folder / "public.git"
    marker = folder / "remote.json"
    state = {}
    if not (cache / "HEAD").is_file():
        cache.mkdir(exist_ok=True)
        git(cache, "init", "--bare", "-q")
    elif not fetch and marker.exists():
        state = json.loads(marker.read_text(encoding="utf8"))
    ref = state.get("head", "")
    started = time.time()
    if state.get("repo") == repo and OID.fullmatch(ref):
        age = started - state["checked"]
        if preview is not None and 0 <= age < 60:
            preview["cacheSeconds"] = int(age)
            return ref, tree(cache, ref)
        current = git(cache, "ls-remote", "--exit-code", url, "refs/heads/main", remote=True)
        if current.split() == [ref.encode(), b"refs/heads/main"]:
            result = tree(cache, ref)
            dump(marker, dict(repo=repo, head=ref, checked=started))
            return ref, result
    git(
        cache,
        "fetch",
        "-q",
        "--depth=1",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-auto-maintenance",
        url,
        "+refs/heads/main:refs/sync/main",
        remote=True,
    )
    ref = git(cache, "rev-parse", "--verify", "refs/sync/main").decode().strip()
    result = tree(cache, ref)
    dump(marker, dict(repo=repo, head=ref, checked=started))
    return ref, result


def dump(path, data):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    os.replace(tmp, path)


def read_local(root, path):
    file = root / path
    if (
        not allowed(path)
        or file.resolve() != file
        or any(
            x.is_symlink() or getattr(x, "is_junction", lambda: False)()
            for x in [file, *file.parents]
            if root in x.parents
        )
    ):
        raise SyncError("链接或路径无效")
    if not file.exists():
        return None
    if not file.is_file() or file.stat().st_size > MAX_FILE:
        raise SyncError("非普通文件或超过 1 MB")
    return file.read_bytes()


def normalized_sources(root, candidates):
    """Resolve LF/CRLF differences in batches without accepting curated documents."""
    ids = sorted({a for a, b in candidates if a and b and OID.fullmatch(a) and OID.fullmatch(b)})
    equivalent = set()
    for start in range(0, len(ids), 32):
        batch = ids[start : start + 32]
        request = "".join(x + "\n" for x in batch).encode()
        sizes = git(root, "cat-file", "--batch-check", data=request).splitlines()
        small = []
        for line in sizes:
            parts = line.split()
            if len(parts) == 3 and parts[1] == b"blob" and int(parts[2]) <= MAX_FILE:
                small.append(parts[0] + b"\n")
        if not small:
            continue
        stream = io.BytesIO(git(root, "cat-file", "--batch", data=b"".join(small)))
        for item in small:
            sha, kind, size = stream.readline().split()
            raw = stream.read(int(size))
            if sha + b"\n" != item or kind != b"blob" or stream.read(1) != b"\n":
                raise SyncError("git")
            clean = raw.replace(b"\r\n", b"\n")
            for version in (clean, clean.replace(b"\n", b"\r\n")):
                equivalent.add((sha.decode(), oid(version)))
    return equivalent


def compare(root, tracked, base, remote):
    changes = []
    blocked = []
    content = {}
    candidates = {}
    excluded = 0
    for path in sorted(tracked | set(base["local"]) | set(remote)):
        if not allowed(path):
            excluded += 1
            continue
        before = base["local"].get(path)
        old = base["public"].get(path)
        now = remote.get(path)
        try:
            raw = read_local(root, path) if path in tracked else None
        except SyncError as exc:
            blocked.append({"path": path, "reason": str(exc)})
            continue
        local = oid(raw) if raw is not None else None
        clean = oid(raw.replace(b"\r\n", b"\n")) if raw is not None else None
        if (
            local == now
            or raw is not None
            and now in (clean, oid(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")))
        ):
            continue
        if before in (local, clean):
            if old != now:
                changes.append({"path": path, "kind": "remote"})
            continue
        if now != old or (now and now.startswith("special:")):
            kind = "conflict"
        elif local is None:
            kind = "delete"
        elif before != old:
            kind = "curated"
            candidates[path] = ((before, old), raw)
        else:
            kind = "update" if now else "add"
        changes.append({"path": path, "kind": kind})
        if kind in ("add", "update"):
            content[path] = raw
    equivalent = normalized_sources(root, [pair for pair, _ in candidates.values()])
    for change in changes:
        path = change["path"]
        if path in candidates:
            pair, raw = candidates[path]
            if pair in equivalent:
                change["kind"] = "update"
                content[path] = raw
        if path not in content:
            continue
        issues = findings(content[path])
        if issues:
            blocked.append({"path": path, "reason": "、".join(issues)})
            del content[path]
    return {"changes": changes, "blocked": blocked, "excluded": excluded}, content


def profile_dir(root):
    key = hashlib.sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest()[:16]
    return Path(os.environ["LOCALAPPDATA"]) / "Personal-Assistant" / "github-sync" / key


def initialize(root, folder, repo, src, public):
    if (
        (folder / "profile.json").exists()
        or not REPO.fullmatch(repo)
        or not OID.fullmatch(src)
        or not OID.fullmatch(public)
    ):
        raise SyncError("profile")
    folder.mkdir(parents=True, exist_ok=True)
    ref, external = remote_tree(repo, folder)
    if ref != public:
        raise SyncError("stale")
    local = tree(root, src)
    dump(
        folder / "profile.json",
        dict(root=str(root), repo=repo, local=local, public=external, base=ref),
    )
    return dict(repo=repo, head=ref, publicFiles=len(external))


def snapshot(root, base, ref, remote):
    tracked = {p.decode() for p in git(root, "ls-files", "--cached", "-z").split(b"\0") if p}
    result, content = compare(root, tracked, base, remote)
    new = [
        s.decode()
        for s in git(
            root, "ls-files", "--others", "--exclude-standard", "-z", "--", *sorted(ROOTS)
        ).split(b"\0")
        if s
    ]
    result["untracked"] = sum(1 for p in new if allowed(p))
    result.update(head=ref, repo=base["repo"], ready=len(content))
    ids = {path: oid(raw) for path, raw in content.items()}
    result["ticket"] = hashlib.sha256(
        json.dumps([ref, result, ids], sort_keys=True).encode()
    ).hexdigest()
    return result, content


def approved(result):
    return (
        result["ready"] > 0
        and not result["blocked"]
        and not any(c["kind"] == "conflict" for c in result["changes"])
    )


def prepare(folder, result, content, ticket):
    if not ticket or result["ticket"] != ticket:
        raise SyncError("stale")
    if not approved(result):
        raise SyncError("blocked")
    package = folder / "packages" / uuid4().hex
    files = package / "files"
    for path, raw in content.items():
        dest = files / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
    plan = dict(
        repo=result["repo"],
        head=result["head"],
        ticket=ticket,
        files={path: oid(raw) for path, raw in content.items()},
    )
    dump(package / "manifest.json", plan)
    dump(
        folder / "latest.json",
        {
            "package": package.name,
            "digest": hashlib.sha256((package / "manifest.json").read_bytes()).hexdigest(),
        },
    )
    return dict(result, package=str(package), count=len(content))


def latest(folder):
    path = folder / "latest.json"
    if not path.exists():
        raise SyncError("no_package")
    state = json.loads(path.read_text(encoding="utf8"))
    uid = state["package"]
    if not re.fullmatch("[0-9a-f]{32}", uid):
        raise SyncError("profile")
    package = folder / "packages" / uid
    raw = (package / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != state["digest"]:
        raise SyncError("tampered")
    return package, json.loads(raw)


def verify(folder, base, head, remote, *, preflight=False, selected=None):
    package, plan = selected or latest(folder)
    files = plan["files"]
    if not files or plan["repo"] != base["repo"]:
        raise SyncError("profile")
    actual = {
        f.relative_to(package / "files").as_posix()
        for f in (package / "files").rglob("*")
        if f.is_file()
    }
    if actual != set(files):
        raise SyncError("tampered")
    for path, digest in files.items():
        raw = read_local(package / "files", path)
        if raw is None or findings(raw) or oid(raw) != digest:
            raise SyncError("tampered")
    remaining = [path for path, digest in files.items() if remote.get(path) != digest]
    if preflight and remaining and plan["head"] != head:
        raise SyncError("stale")
    if not remaining and not preflight:
        base["local"].update(files)
        base["public"].update(files)
        base["base"] = head
        dump(folder / "profile.json", base)
    return dict(
        repo=base["repo"],
        head=head,
        package=str(package),
        remaining=remaining,
        count=len(files),
        verified=not remaining,
    )


def public_commit(cache, head, remote, content, repo):
    """Build one commit from reviewed bytes, never from the development index."""
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        work = Path(tmp)
        index = work / "index"
        git(cache, "read-tree", head, index=index)
        paths = []
        entries = bytearray()
        for n, (name, raw) in enumerate(content.items()):
            if not allowed(name) or findings(raw):
                raise SyncError("blocked")
            blob = work / str(n)
            blob.write_bytes(raw)
            paths.append(blob.relative_to(cache).as_posix() + "\n")
            entries.extend(f"100644 {oid(raw)}\t{name}\0".encode())
        hashes = git(
            cache,
            "hash-object",
            "-w",
            "--no-filters",
            "--stdin-paths",
            data="".join(paths).encode(),
        )
        expected = {p: oid(raw) for p, raw in content.items()}
        if hashes.decode().splitlines() != list(expected.values()):
            raise SyncError("tampered")
        git(cache, "update-index", "-z", "--index-info", index=index, data=bytes(entries))
        newtree = git(cache, "write-tree", index=index).decode().strip()
        if tree(cache, newtree) != {**remote, **expected}:
            raise SyncError("unexpected_tree")
        owner = repo.split("/")[0]
        return (
            git(
                cache,
                "-c",
                "user.name=" + owner,
                "-c",
                "user.email=" + owner + "@users.noreply.github.com",
                "commit-tree",
                newtree,
                "-p",
                head,
                "-m",
                f"Sync {len(expected)} reviewed project files",
            )
            .decode()
            .strip()
        )


def publish(root, folder, base, repo, package_id, confirmation):
    package, plan = latest(folder)
    if (
        repo != base["repo"]
        or package.name != package_id
        or not confirmation
        or confirmation != plan["ticket"]
    ):
        raise SyncError("confirmation")
    head, remote = remote_tree(repo, folder)
    checked = verify(folder, base, head, remote, preflight=True, selected=(package, plan))
    if checked["verified"]:
        return verify(folder, base, head, remote, selected=(package, plan))
    result, content = snapshot(root, base, head, remote)
    if result["ticket"] != confirmation or not approved(result):
        raise SyncError("stale")
    if {p: oid(raw) for p, raw in content.items()} != plan["files"]:
        raise SyncError("tampered")
    cache = folder / "public.git"
    commit = public_commit(cache, head, remote, content, repo)
    # A failed response can still mean the push succeeded. Invalidate previews first.
    dump(folder / "remote.json", {})
    git(
        cache,
        "push",
        "--no-follow-tags",
        "--porcelain",
        public_url(repo),
        commit + ":refs/heads/main",
        remote=True,
        publish=True,
    )
    try:
        after, external = remote_tree(repo, folder, fetch=True)
        if after != commit or external != {**remote, **plan["files"]}:
            raise SyncError("push_unverified")
        return verify(folder, base, after, external, selected=(package, plan))
    except Exception:
        raise SyncError("push_unverified") from None


def execute(
    root, action, ticket=None, *, refresh=False, repo=None, package_id=None, confirmation=None
):
    folder = profile_dir(root)
    path = folder / "profile.json"
    if not path.exists():
        raise SyncError("unconfigured")
    base = json.loads(path.read_text(encoding="utf8"))
    if base["root"] != str(root):
        raise SyncError("profile")
    if action == "publish":
        return publish(root, folder, base, repo, package_id, confirmation)
    preview = {}
    head, remote = remote_tree(
        base["repo"], folder, preview=preview if action == "check" and not refresh else None
    )
    if action in ("verify", "preflight"):
        selected = latest(folder)
        result = verify(
            folder, base, head, remote, preflight=action == "preflight", selected=selected
        )
        if action == "preflight" and result["remaining"]:
            _, plan = selected
            if snapshot(root, base, head, remote)[0]["ticket"] != plan["ticket"]:
                raise SyncError("stale")
        return result
    result, content = snapshot(root, base, head, remote)
    result["canPrepare"] = approved(result)
    if action == "check":
        return dict(result, **preview)
    if action == "plan":
        return prepare(folder, result, content, result["ticket"]) if approved(result) else result
    if action == "prepare":
        return prepare(folder, result, content, ticket)
    raise SyncError("invalid")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["init", "check", "prepare", "preflight", "verify", "plan", "publish"]
    )
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--package")
    parser.add_argument("--confirm")
    parser.add_argument("--ticket")
    parser.add_argument("--repo")
    parser.add_argument("--local-base")
    parser.add_argument("--public-base")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        if args.action == "init":
            result = initialize(
                root,
                profile_dir(root),
                args.repo or "",
                args.local_base or "",
                args.public_base or "",
            )
        else:
            result = execute(
                root,
                args.action,
                args.ticket,
                refresh=args.refresh,
                repo=args.repo,
                package_id=args.package,
                confirmation=args.confirm,
            )
    except SyncError as exc:
        result = {"error": str(exc)}
    except Exception:
        result = {"error": "local"}
    print(json.dumps(result, ensure_ascii=False))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
