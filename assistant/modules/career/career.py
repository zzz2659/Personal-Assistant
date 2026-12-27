"""Career use cases. External inference is always an explicit, previewed step."""
import asyncio
import copy
import hashlib
import json
from assistant.contracts.ports import Failure, integer, string
from assistant.domains.career import interview


def view(item):
    result = copy.deepcopy(item)
    data = result["data"]
    if data["phase"] != "done":
        for turn in data["turns"]:
            turn.pop("variant", None)
            if data["mode"] == "strict":
                turn.pop("feedback", None)
            if "answer" not in turn:
                break
        data["turns"] = data["turns"][: 1 + sum("answer" in t for t in data["turns"])]
    return {"session": result}


class Career:
    def __init__(self, store, chat, redact, write, opening=None):
        self.opening = opening
        self.store, self.chat, self.redact, self.write = store, chat, redact, write
        self.pending = set()

    def load(self, body):
        return self.store.load(integer(body.get("id")), integer(body.get("rev")))

    async def library(self, body):
        return dict(
            **self.store.library(),
            models=list(self.chat.model.available()),
            default=self.chat.model.default
        )

    async def session(self, body):
        return view(self.store.load(integer(body.get("id"))))

    async def sanitize(self, body):
        return {
            key: self.redact(string(body.get(key), limit))
            for key, limit in (("resume", 12000), ("job", 6000), ("label", 80), ("title", 80))
        }

    async def match(self, body):
        if body.get("confirmed") is not True:
            raise Failure("forbidden")

        def material(name, limit):
            value = body.get(name)
            if not isinstance(value, dict) or set(value) != {"name", "text"}:
                raise Failure("invalid")
            title = self.redact(string(value["name"], 80))
            text = self.redact(string(value["text"], limit))
            if len(text.splitlines()) > 400 or "\0" in text:
                raise Failure("large")
            return dict(name=title, text=text)

        resume, job = material("resume", 12000), material("job", 6000)
        data = await asyncio.to_thread(
            interview.prepare,
            resume["text"],
            job["text"],
            body.get("mode"),
            body.get("round"),
            body.get("minutes"),
        )
        if "job_id" in body:
            source = self.opening(body["job_id"])
            if job["text"] != self.redact(source["text"].strip()) or job["name"] != self.redact(
                source["title"].strip()
            ):
                raise Failure("conflict")
            data.update(job_id=source["job_id"], company=source["company"])
        return view(self.store.create(resume, job, data))

    async def step(self, body):
        item = self.load(body)
        if body.get("op") == "retest":
            return view(
                self.store.create(
                    item["resume"], item["job"], interview.retest(item, body.get("index"))
                )
            )
        interview.advance(item, body)
        return view(self.store.update(item))

    def payload(self, item, body):
        model = string(body.get("model"), 200)
        if model not in self.chat.model.available():
            raise Failure("unsupported")
        turns = item["data"]["turns"]
        index = integer(body.get("index"), 0, len(turns) - 1)
        turn = turns[index]
        task = body.get("task")
        if task == "ask":
            if item["data"]["phase"] != "active" or index != sum("answer" in t for t in turns):
                raise Failure("conflict")
        elif task == "review":
            if item["data"]["phase"] != "done" or "answer" not in turn:
                raise Failure("conflict")
        else:
            raise Failure("invalid")
        payload = dict(
            task=task,
            岗位=item["job"]["name"],
            轮次=item["data"]["round"],
            目标=turn["label"],
            材料=turn["source"],
            问题=turn["text"],
        )
        if task == "review":
            payload["原答"] = turn["answer"]
        text = self.redact(json.dumps(payload, ensure_ascii=False, indent=2))
        key = json.dumps([item["id"], item["rev"], model, index, text], ensure_ascii=False)
        return dict(model=model, text=text, ticket=hashlib.sha256(key.encode()).hexdigest())

    async def preview(self, body):
        return self.payload(self.load(body), body)

    async def coach(self, body):
        item = self.load(body)
        preview = self.payload(item, body)
        if not preview["ticket"] == body.get("ticket") or body.get("consent") is not True:
            raise Failure("forbidden")
        if self.pending or self.chat.stopping or len(self.chat.running) >= self.chat.parallelism:
            raise Failure("busy")
        model = preview["model"]
        task = asyncio.create_task(
            self.chat.model.complete(
                preview["text"], [], model, self.chat.documents.skill("career.interview")
            )
        )
        self.pending.add(task)
        self.chat.track(task)
        task.add_done_callback(self.pending.discard)
        try:
            output = await asyncio.wait_for(asyncio.shield(task), 110)
            if not isinstance(output, str) or not output.strip():
                raise Failure("coach")
            output = output.strip()
            turn = item["data"]["turns"][body["index"]]
            if body["task"] == "ask":
                if (
                    len(output) > 360
                    or output[-1] not in "？?"
                    or output.count("？") + output.count("?") != 1
                ):
                    raise Failure("coach")
                turn.update(text=output, author=model + " · 自拟")
            else:
                if len(output) > 1800 or len(output) < 12:
                    raise Failure("coach")
                turn.update(comment=output, reviewer=model)
        except Failure:
            raise
        except Exception:
            raise Failure("coach") from None
        return view(self.store.update(item))

    async def export(self, body):
        item = self.load(body)
        try:
            path = await asyncio.to_thread(self.write, item["id"], interview.report(item))
        except OSError:
            raise Failure("write") from None
        return {"path": path}
