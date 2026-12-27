"""Reusable career text, separate from the application PDF and interview sessions."""
from datetime import date
from uuid import uuid4

from assistant.adapters.storage.career_tools import Records
from assistant.contracts.ports import Failure, string

GROUPS = ("个人总结", "基本信息", "教育经历", "专业技能", "项目经历", "科研成果", "面试问答", "沟通文案", "待补充")


class ProfileLibrary(Records):
    def __init__(self, folder, profile):
        super().__init__(folder, "career-profile")
        self.profile = profile

    def checked(self, item, version):
        if not isinstance(item, dict) or item.get("group") not in GROUPS:
            raise Failure("invalid")
        return dict(
            group=item["group"],
            title=string(item.get("title"), 80),
            text=string(item.get("text"), 4000),
            source=string(item.get("source"), 220),
            updated=date.today().isoformat(),
            resume=version,
        )

    def seed(self, items):
        """First local import only. No bulk overwrite from the desktop API."""
        if self.path.exists() or not items or len(items) > 150:
            raise Failure("conflict")
        version = self.profile().get("revision", "")
        rows = [dict(self.checked(i, version), id=uuid4().hex, revision=uuid4().hex) for i in items]
        if len({r["title"].casefold() for r in rows}) != len(rows):
            raise Failure("duplicate")
        self.write(rows)

    async def invoke(self, body):
        rows = self.read()
        op = body.get("op")
        version = self.profile().get("revision", "")
        if op == "save":
            if body.get("baseline") != version:
                raise Failure("conflict")
            item = self.checked(body, version)
            if any(
                r["id"] != body.get("id") and r["title"].casefold() == item["title"].casefold()
                for r in rows
            ):
                raise Failure("duplicate")
            if not body.get("id") and len(rows) >= 150:
                raise Failure("invalid")
            self.change(rows, body, item)
        elif op == "remove":
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            self.change(rows, body, None)
        elif op != "list":
            raise Failure("invalid")
        result = []
        for row in rows:
            stale = row.pop("resume", "") != version
            result.append(dict(row, stale=stale))
        return {"result": dict(rows=result, groups=GROUPS, baseline=version)}
