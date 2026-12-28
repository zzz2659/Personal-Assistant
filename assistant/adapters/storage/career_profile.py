"""Encrypted application dossier. The two legacy vaults stay available for rollback."""
from datetime import date
from uuid import uuid4

from assistant.adapters.storage.career_tools import Records
from assistant.adapters.documents.career import redact
from assistant.domains.career.applications import KEYWORDS
from assistant.domains.career.dossier import (
    SCHEMA,
    LONG,
    SINGLE,
    form,
    identity,
    make_row,
    migrate,
    current_education,
    from_form,
)
from assistant.contracts.ports import Failure, string

GROUPS = ("个人总结", "基本信息", "教育经历", "专业技能", "项目经历", "科研成果", "面试问答", "沟通文案", "待补充")


class ProfileLibrary(Records):
    def __init__(self, folder, profile):
        super().__init__(folder, "career-profile")
        self.profile = profile
        self.store = Records(folder, "career-dossier")
        self.busy = lambda: False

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
        if self.store.path.exists() or self.path.exists() or not items or len(items) > 150:
            raise Failure("conflict")
        version = self.profile().get("revision", "")
        rows = [dict(self.checked(i, version), id=uuid4().hex, revision=uuid4().hex) for i in items]
        if len({r["title"].casefold() for r in rows}) != len(rows):
            raise Failure("duplicate")
        self.write(rows)

    def load(self):
        saved = self.store.read()
        if saved:
            return saved[0]
        pdf, old = self.profile(), self.read()
        state = migrate(old, pdf)
        if old or pdf:
            self.store.write([state])
        return state

    def pdf(self, state):
        return state["pdf"] if "pdf" in state else self.profile()

    def version(self, state):
        return self.pdf(state).get("revision", "")

    def baseline(self, state):
        return state["revision"] + ":" + self.version(state)

    def commit(self, state):
        if self.busy():
            raise Failure("busy")
        if len(state["rows"]) > 150:
            raise Failure("invalid")
        state["revision"] = uuid4().hex
        self.store.write([state])

    def summary(self, state=None):
        state = state or self.load()
        version = self.version(state)
        return redact(
            "\n\n".join(
                g + "\n" + r["text"]
                for g in SCHEMA
                if g != "基本信息"
                for r in state["rows"]
                if r["group"] == g and r["resume"] == version
            )
        )

    def application(self):
        state = self.load()
        pdf = self.pdf(state)
        if not pdf and not state["rows"]:
            return {}
        text = self.summary(state).casefold()
        return dict(
            pdf,
            fields=form(state["rows"]),
            revision=self.baseline(state),
            skills=[k for k in KEYWORDS if k.casefold() in text],
        )

    @staticmethod
    def put(state, group, fields, version, uid=None):
        row = make_row(group, fields, version, uid)
        rows = state["rows"]
        key = identity(group, fields)
        if any(r["id"] != uid and identity(r["group"], r["fields"]) == key for r in rows):
            raise Failure("duplicate")
        if uid:
            index = next(
                (i for i, r in enumerate(rows) if r["id"] == uid and r["group"] == group), None
            )
            if index is None:
                raise Failure("conflict")
            if "legacy" in rows[index]:
                row["legacy"] = rows[index]["legacy"]
            rows[index] = row
        else:
            rows.append(row)

    def update_form(self, fields):
        state = self.load()
        rows = state["rows"]
        for group, values in from_form(fields).items():
            row = (
                current_education(rows)
                if group == "教育经历"
                else next((r for r in rows if r["group"] == group), None)
            )
            extra = {k: v for k, v in row["fields"].items() if k not in fields} if row else {}
            if extra or values:
                self.put(state, group, {**extra, **values}, self.version(state), row and row["id"])
            elif row:
                rows.remove(row)
        self.commit(state)

    def import_rows(self, state, items, pdf=None):
        if pdf:
            previous = self.version(state)
            state["pdf"] = pdf
            for r in state["rows"]:
                if r["resume"] == previous:
                    r["resume"] = pdf["revision"]
        for item in items:
            self.put(
                state,
                item["group"],
                {**item["before"], **item["changes"]},
                self.version(state),
                item["id"] or None,
            )
        self.commit(state)

    def display(self, state):
        pdf = self.pdf(state)
        version = pdf.get("revision", "")
        rows = [dict(r, source="本机求职档案", stale=r["resume"] != version) for r in state["rows"]]
        for row in rows:
            del row["resume"]
        return dict(
            rows=rows,
            groups=list(SCHEMA),
            schema=SCHEMA,
            singles=SINGLE,
            long=LONG,
            baseline=self.baseline(state),
            attachment=pdf.get("filename", ""),
            review=state["review"],
            summary=self.summary(state),
        )

    async def invoke(self, body):
        state = self.load()
        op, uid = body.get("op"), body.get("id")
        if op == "list":
            return {"result": self.display(state)}
        if op not in ("save", "remove", "archive"):
            raise Failure("invalid")
        if (op != "remove" or "baseline" in body) and body.get("baseline") != self.baseline(state):
            raise Failure("conflict")
        rows = state["review"] if op == "archive" else state["rows"]
        if uid or op != "save":
            old = next(
                (r for r in rows if r["id"] == uid and r["revision"] == body.get("revision")), None
            )
            if not old:
                raise Failure("conflict")
        if op == "save":
            group, fields = body.get("group"), body.get("fields")
            if fields is None:
                item = self.checked(body, self.version(state))
                if group in ("个人总结", "专业技能"):
                    group = "自我评价" if group == "个人总结" else group
                    fields = {group: item["text"]}
                elif group == "项目经历":
                    fields = dict(old["fields"]) if uid else {}
                    fields.update(项目名称=item["title"], 项目介绍=item["text"])
                else:
                    raise Failure("invalid")
            self.put(state, group, fields, self.version(state), uid)
        else:
            if body.get("confirmed") is not True:
                raise Failure("forbidden")
            rows.remove(old)
        self.commit(state)
        return {"result": self.display(state)}
