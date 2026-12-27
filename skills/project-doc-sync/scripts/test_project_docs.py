"""Exercise the installed Git gate in a disposable project, never the caller's repo."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("project_docs.py").resolve()


class DocsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "另一个 project"
        self.root.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory",
                        GIT_CONFIG_VALUE_0=self.root.resolve().as_posix())
        self.cli = [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT)]
        self.git = ["git", "-c", "user.name=Docs Test", "-c", "user.email=docs-test@localhost"]
        self.call(*self.git, "init", "-q", "--template=")

    def call(self, *args, ok=True):
        proc = subprocess.run(args, env=self.env, cwd=self.root, capture_output=True)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr.decode("utf8", "replace"))
        return proc.stderr.decode("utf8", "replace")

    def fill(self):
        self.call(*self.cli, "init")
        for file in self.root.rglob("*.md"):
            data = file.read_text(encoding="utf8")
            if "〔待核实〕" in data:
                file.write_text(data.replace("〔待核实〕", "隔离示例"), encoding="utf8")

    def test_init_and_existing_rules(self):
        readme = self.root / "README.md"
        readme.write_bytes(b"# Original\n")
        self.call(*self.cli, "init")
        self.call(*self.cli, "check", ok=False)
        self.fill()
        self.call(*self.cli, "check")
        self.assertEqual(len(list(self.root.rglob("*.md"))), 9)
        self.assertEqual(readme.read_bytes(), b"# Original\n")
        self.assertFalse((self.root / ".git/hooks/pre-commit").exists())

    def test_hook_and_staged_evidence(self):
        self.fill()
        self.call(*self.cli, "install-hook")
        self.call(*self.cli, "install-hook")
        self.call(*self.git, "add", ".")
        self.call(*self.git, "commit", "-qm", "baseline")
        (self.root / "main.py").write_bytes(b"print(1)\n")
        self.call(*self.git, "add", "main.py")
        for file in ("CHANGELOG.md", "docs/PROJECT_STATUS.md", "docs/TODO.md", "docs/HANDOFF.md"):
            with (self.root / file).open("a", encoding="utf8") as out:
                out.write("\nTEST-01\n")
        err = self.call(*self.git, "commit", "-qm", "missing", ok=False)
        self.assertIn("docs/HANDOFF.md", err)
        self.call(*self.git, "add", "docs")
        self.assertIn("CHANGELOG.md", self.call(*self.cli, "check", "--staged", ok=False))
        self.call(*self.git, "add", "CHANGELOG.md")
        self.call(*self.git, "commit", "-qm", "complete")
        readme = self.root / "README.md"
        readme.write_bytes(b"[bad](docs/missing.md)\n")
        self.call(*self.git, "add", "README.md")
        readme.write_bytes(b"[ok](docs/TODO.md)\n")
        self.call(*self.cli, "check")
        self.assertIn("missing.md", self.call(*self.git, "commit", "-qm", "bad link", ok=False))
        self.call(*self.git, "add", "README.md")
        self.call(*self.git, "commit", "-qm", "docs only")
        self.call(*self.cli, "remove-hook")
        self.assertFalse((self.root / ".git/hooks/pre-commit").exists())

    def test_leave_custom_hooks_alone(self):
        self.fill()
        hook = self.root / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"# custom")
        self.call(*self.cli, "install-hook", ok=False)
        self.call(*self.cli, "remove-hook", ok=False)
        self.assertEqual(hook.read_bytes(), b"# custom")
        self.call(*self.git, "config", "core.hooksPath", "custom")
        self.call(*self.cli, "install-hook", ok=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
