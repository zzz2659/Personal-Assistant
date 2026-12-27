"""Deterministic publication checks. Return categories and line numbers, never matches."""
from pathlib import PurePosixPath
import re

ROOTS = {"assistant", "docs", "scripts", "skills", "tests", "web"}
MAX_FILE = 1024 * 1024
PRIVATE = {
    "cache",
    "logs",
    "data",
    "mobile",
    "legacy",
    "exports",
    "backups",
    "backup",
    "node_modules",
    "runtime",
    "engine",
    "private",
    "secrets",
    "credentials",
    "__pycache__",
    "hermes-agent",
    "venv",
    "workspace",
    "release",
}
RULES = {
    "密钥或令牌": r"(?i)(?<![\w-])(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[\w-]{15,}|github_pat_[\w-]{16,}|(?:ASIA|AKIA)[A-Z0-9]{16}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{8,}|Bearer[ \t]+[a-z0-9_.+/=-]{15,})",
    "明文凭据": r"""(?i)(?:api[_-]?key|auth[_-]?token|password|secret|access[_-]?token|client[_-]?secret|passwd|token)["']?\s*[:=]\s*["']?[a-z0-9_./+~=-]{10,}""",
    "私钥": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "含凭据地址": r"(?i)https?://[^\s/]+:[^\s/@]+@",
    "本机路径": r"(?i)(?:[a-z]:[\\/](?:users|documents and settings)[\\/]|(?<![\w])[a-z]:\\[^\s\\]+\\|/(?:users|home)/[\w.-]+/)",
    "内网地址": r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?!\d)",
    "个人联系方式": r"(?i)(?:[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|wxid_[\w-]+)",
}


def findings(raw):
    if len(raw) > MAX_FILE or b"\0" in raw:
        return ["非文本或超过 1 MB"]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        return ["非 UTF-8 文本"]
    return [
        f"{label} · 第 {text.count(chr(10),0,m.start())+1} 行"
        for label, pattern in RULES.items()
        if (m := re.search(pattern, text))
    ]


def allowed(name):
    p = PurePosixPath(name)
    parts = p.parts
    if (
        not parts
        or str(p) != name
        or p.is_absolute()
        or ".." in parts
        or not re.fullmatch(r"[\w./() \-]+", name)
        or findings(name.encode())
    ):
        return False
    if name == ".gitignore":
        return True
    if any(
        part.startswith(".")
        or part.endswith((" ", "."))
        or part.lower() in PRIVATE
        or re.fullmatch(r"(?i)(?:CON|PRN|AUX|NUL|COM\d|LPT\d)(?:\..*)?", part)
        for part in parts
    ):
        return False
    if name.lower() in {"docs/p0.md", "docs/手机安装.md"}:
        return False
    if re.search(
        r"(?i)(?:^|[./_-])(?:api[_-]?key|token|password|secret|credentials?|env|resume|简历|隐私|聊天记录)(?:[./_-]|$)",
        name,
    ):
        return False
    if len(parts) == 1:
        return name in {"README.md", "setup.ps1"} or p.suffix == ".cmd"
    return parts[0] in ROOTS and p.suffix.lower() in {
        ".py",
        ".md",
        ".css",
        ".html",
        ".js",
        ".cmd",
        ".ps1",
        ".yaml",
        ".yml",
        ".txt",
    }
