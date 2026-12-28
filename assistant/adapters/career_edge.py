"""Open the official site interactively. Only Edge manages website sessions."""
import os
from pathlib import Path
import re
import subprocess
import winreg
from assistant.contracts.ports import Failure


def edge_path():
    for key in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(key):
            exe = Path(os.environ[key]) / "Microsoft/Edge/Application/msedge.exe"
            if exe.is_file():
                return exe
    raise Failure("edge")


def check_policy():
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Policies\Microsoft\Edge") as key:
                winreg.QueryValueEx(key, "UserDataDir")
        except FileNotFoundError:
            continue
        raise Failure("edge")


def profile_dir(folder, uid):
    if not re.fullmatch("[0-9a-f]{32}", uid):
        raise Failure("invalid")
    try:
        check_policy()
        root = folder.resolve() / "career-edge"
        profile = root / uid
        if root.resolve() != root or profile.resolve() != profile:
            raise Failure("edge")
        profile.mkdir(parents=True, exist_ok=True)
        return profile
    except (OSError, RuntimeError):
        raise Failure("edge") from None


def open_window(folder, uid, url):
    profile = profile_dir(folder, uid)
    exe = edge_path()
    try:
        return subprocess.Popen(
            [
                str(exe),
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--new-window",
                url,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            env={
                k: v
                for k, v in os.environ.items()
                if k.upper()
                in {
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "SYSTEMROOT",
                    "WINDIR",
                    "TEMP",
                    "TMP",
                    "PROGRAMDATA",
                    "PROGRAMFILES",
                    "PROGRAMFILES(X86)",
                    "PROGRAMW6432",
                    "HOMEDRIVE",
                    "HOMEPATH",
                    "USERNAME",
                    "PUBLIC",
                    "COMSPEC",
                    "PATH",
                    "SYSTEMDRIVE",
                    "ALLUSERSPROFILE",
                }
            },
        )
    except (OSError, RuntimeError):
        raise Failure("edge") from None
