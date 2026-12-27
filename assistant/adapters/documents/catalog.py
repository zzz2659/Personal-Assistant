"""Prompt-only discovery. Never import code, links or permissions from a skill."""
import re
from assistant.contracts.ports import Failure


class Catalog:
    def __init__(self, root):
        self.root = root.resolve()
        self.items = {}
        self.rejected = 0
        self.refresh()

    def refresh(self):
        found = {}
        conflicts = set()
        rejected = 0
        for domain in ("career", "research"):
            for path in sorted((self.root / domain).glob("*/SKILL.md")):
                try:
                    if path.resolve() != path or path.stat().st_size > 65536:
                        raise ValueError
                    raw = path.read_text(encoding="utf-8-sig")
                    header, sep, body = raw.partition("\n---\n")
                    if not sep or not header.startswith("---\n") or not body.strip():
                        raise ValueError
                    meta = {}
                    for line in header.splitlines()[1:]:
                        key, _, value = line.partition(":")
                        if key in ("name", "description", "enabled"):
                            if key in meta:
                                raise ValueError
                            meta[key] = value.strip().strip("'\"")
                    if meta.get("enabled", "true").lower() == "false":
                        continue
                    name = meta.get("name", "")
                    if (
                        not re.fullmatch(domain + r"-[a-z0-9]+(?:-[a-z0-9]+)*", name)
                        or len(name) > 64
                        or not meta.get("description")
                    ):
                        raise ValueError
                    if name in found or name in conflicts:
                        conflicts.add(name)
                        found.pop(name, None)
                        raise ValueError
                    found[name] = dict(
                        domain=domain,
                        name=name,
                        description=meta["description"][:500],
                        body=body.strip(),
                    )
                except (OSError, ValueError, RuntimeError):
                    rejected += 1
        self.items = found
        self.rejected = rejected + len(conflicts)

    def get(self, name, domain):
        self.refresh()
        item = self.items.get(name)
        if not item or item["domain"] != domain:
            raise Failure("missing")
        return item

    def match(self, text):
        if not text.startswith("/技能 "):
            return None
        self.refresh()
        return self.items.get(text.split()[1])

    async def invoke(self, body):
        self.refresh()
        return dict(
            result=dict(
                skills=[{k: v for k, v in x.items() if k != "body"} for x in self.items.values()],
                rejected=self.rejected,
            )
        )
