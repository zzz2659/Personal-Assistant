"""Local nine-document scaffolding and Git index checks. Python 3.9+."""
import argparse
import os
from pathlib import Path
import posixpath
import re
import shlex
import subprocess
import sys
from urllib.parse import unquote, urlsplit

REQUIRED = ("docs/PROJECT_STATUS.md", "docs/TODO.md", "docs/HANDOFF.md", "CHANGELOG.md")
SEED = {
    "AGENTS.md": ("项目开发约定", "长期约束与验证要求"),
    "README.md": ("项目介绍", "目标与功能", "安装与启动"),
    "CHANGELOG.md": ("版本记录", "未发布"),
    "docs/PROJECT_STATUS.md": ("项目状态", "当前能力", "验证证据与限制"),
    "docs/ROADMAP.md": ("路线图", "当前阶段", "候选方向与退出条件"),
    "docs/ARCHITECTURE.md": ("架构", "模块与依赖", "数据流和权限边界"),
    "docs/DEVELOPMENT.md": ("开发流程", "环境与运行", "测试与交付"),
    "docs/TODO.md": ("任务清单", "编号、状态与验收条件", "最近完成"),
    "docs/HANDOFF.md": ("新对话交接", "已完成与验证", "未验项与下一步"),
}
RULE = """开始前阅读 [交接](docs/HANDOFF.md)、[状态](docs/PROJECT_STATUS.md) 和[任务](docs/TODO.md)。
每次开发完成、提交前调用 $project-doc-sync。核对九份文档，更新状态、任务、交接、版本记录，
其余按实际变化维护。保留已有改动与隐私边界。文档维护不附带发布授权。"""
MARKER = "〔待核实〕"


def init(root):
    for name, (title, *sections) in SEED.items():
        path = root / name
        if path.is_symlink() or path.parent.resolve() != path.parent:
            raise ValueError(f"跳过链接或重定向目录，请手工核对 {name}")
        if path.exists():
            continue
        path.parent.mkdir(exist_ok=True)
        with path.open("x", encoding="utf-8") as out:
            out.write(f"# {title}\n\n")
            if name == "AGENTS.md":
                out.write(RULE + "\n\n")
            for heading in sections:
                out.write(f"## {heading}\n\n{MARKER}\n\n")
        print("新增", name)
    print("请依据源码填充新文件，并核对已有 AGENTS.md 的收尾规则。")


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root).decode("utf-8")


def git_root(root):
    if git(root, "rev-parse", "--show-prefix").strip():
        raise ValueError("请指定 Git 工作区根目录")


def index(root):
    git_root(root)
    paths = set()
    for entry in git(root, "ls-files", "--stage", "-z").split("\0"):
        if entry:
            meta, name = entry.split("\t", 1)
            mode, _, stage = meta.split()
            if stage != "0":
                raise ValueError("存在尚未解决的合并冲突")
            if mode.startswith("100"):
                paths.add(name)
    changed = set(git(root, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0"))
    changed.discard("")
    return paths, changed


def links(text):
    # Ordinary inline Markdown paths only. No network, anchors or code examples.
    fence = ""
    for line in text.splitlines():
        match = re.match(r"^\s*(" + chr(96) + r"{3,}|~{3,})", line)
        if match:
            mark = match[1]
            if not fence:
                fence = mark
            elif mark.startswith(fence):
                fence = ""
            continue
        if not fence:
            line = re.sub(chr(96) + r".*?" + chr(96), "", line)
            for match in re.finditer(r"\]\(\s*(?:<([^>]+)>|([^\s()]+))\s*(?:[\"'][^\"']*[\"'])?\)", line):
                dest = urlsplit(match[1] or match[2])
                if dest.path and not (dest.scheme or dest.netloc or dest.path.startswith("/")):
                    yield unquote(dest.path).replace("\\", "/")


def check(root, staged):
    paths, changed = index(root) if staged else (None, set())
    errors = []

    def exists(name, directory=False):
        if name == ".." or name.startswith("../"):
            return False
        if paths is not None:
            prefix = name.rstrip("/") + "/" if name != "." else ""
            return name in paths or (directory and any(p.startswith(prefix) for p in paths))
        path = root / name
        if not path.resolve().is_relative_to(root):
            return False
        return path.exists() if directory else path.is_file()

    for name in SEED:
        if not exists(name):
            errors.append(f"缺少 {name}")
            continue
        body = (git(root, "show", ":" + name) if staged else
                (root / name).read_text(encoding="utf-8-sig")).lstrip("\ufeff")
        if not body.strip() or MARKER in body:
            errors.append(f"未填完 {name}")
        for target in links(body):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            if not exists(path, directory=True):
                errors.append(f"{name} 链接失效 {target}")
    if any(not p.lower().endswith((".md", ".mdx", ".rst", ".adoc")) for p in changed):
        for name in REQUIRED:
            if name not in changed:
                errors.append(f"本次开发缺少同步记录 {name}")
    if errors:
        raise ValueError("\n".join(errors))
    print("九份文档完整，常规相对链接通过。" + ("已核对暂存范围。" if staged else "检查范围为工作区。"))


def hook(root, remove):
    git_root(root)
    config = subprocess.run(["git", "config", "--get", "core.hooksPath"],
                            cwd=root, stdout=subprocess.PIPE)
    if config.returncode != 1:
        raise ValueError("请保留自定义 hooksPath，在已有流程中接入 check --staged")
    gitdir = Path(git(root, "rev-parse", "--absolute-git-dir").strip()).resolve()
    if (root / ".git").is_symlink() or gitdir != root / ".git":
        raise ValueError("请在普通独立仓库安装，链接工作区需手动接入")
    path = gitdir / "hooks" / "pre-commit"
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError("拒绝修改重定向的 Git 钩子")
    interpreter = shlex.quote(Path(sys.executable).as_posix())
    script = shlex.quote(Path(__file__).resolve().as_posix())
    command = f"exec {interpreter} -I -B -X utf8 {script} check --staged"
    data = ("#!/bin/sh\n# project-doc-sync\n" + command + "\n").encode("utf-8")
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("保留已有 pre-commit，请手工合并 check --staged")
        if remove:
            path.unlink()
            print("已移除本工具的提交检查")
            return
    elif remove:
        print("本项目未安装该钩子")
        return
    else:
        check(root, False)
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    path.chmod(0o755)
    print("已启用本仓库暂存区文档检查")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "init", "install-hook", "remove-hook"])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()
    if args.staged and args.action != "check":
        parser.error("--staged 仅用于 check")
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        parser.error("根目录必须是已有目录")
    if args.action == "init":
        init(root)
    elif args.action == "check":
        check(root, args.staged)
    else:
        hook(root, args.action == "remove-hook")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
