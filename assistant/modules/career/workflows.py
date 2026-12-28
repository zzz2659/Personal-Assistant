"""Safe, repeatable read-only workflows. Never open an account, fill a form or send a prompt."""
import re
from assistant.application.agent import MainAgent
from assistant.domains.career.evidence import SKILLS

ALIASES = {
    "三维重建": "3D|三维|点云|空间智能|重建",
    "计算机视觉": "视觉|图像|视频|多模态",
    "医疗影像": "医疗|医学|影像",
    "AI": "AI|算法|智能|模型|Agent|学习|多模态",
    "后端": "后端|服务端|后台|Java|Golang",
    "算法": "算法|机器学习",
    "综合推荐": ".",
}


class CareerWorkflow:
    def __init__(self, tools):
        self.tools = tools

    async def run(self, name, term, progress, stages=None):
        plan = MainAgent.workflow(name, term, stages)
        refresh = name == "refresh"
        sources = []
        items = []
        warnings = []
        for op, label in zip(plan["order"], plan["steps"]):
            progress(label)
            if op == "source":
                result = (
                    await self.tools.invoke("jobs.search" if refresh else "jobs.list", term=term)
                )["result"]
                warnings = list(result.get("warnings", []))
            elif op == "filter":
                candidates = [
                    r
                    for r in result["rows"]
                    if not r["state"]
                    and (not refresh or r["job_id"] in result["verified"])
                    and re.search(ALIASES[term], r["title"] + " " + r["description"], re.I)
                ]
                rows = [r for r in candidates if not r["issues"]]
                if not result["profile"].get("filename"):
                    warnings.append("未设置投递简历，请导入 PDF 并核实出勤条件")
                if len(candidates) > len(rows):
                    warnings.append(f"{len(candidates)-len(rows)} 个岗位需核对条件或刷新，请查看「需核对」")
                items = [
                    dict(
                        job_id=job["job_id"],
                        title=job["company"] + " · " + job["title"],
                        score=job["score"],
                        references=[],
                        focus=[],
                    )
                    for job in rows
                ]
            elif op == "profile" and items:
                library = (await self.tools.invoke("jobs.profile"))["result"]
                sources = [
                    x
                    for x in library["rows"]
                    if not x["stale"] and x["group"] in ("项目经历", "专业技能", "科研成果")
                ]
                for job, item in zip(rows, items):
                    ranked = sorted(
                        (
                            (sum(k.lower() in x["text"].lower() for k in job["skills"]), x)
                            for x in sources
                        ),
                        key=lambda p: -p[0],
                    )
                    item["references"] = [x["id"] for score, x in ranked if score][:2]
            elif op == "focus":
                for job, item in zip(rows, items):
                    facts = "\n".join(x["text"] for x in sources if x["id"] in item["references"])[
                        :8000
                    ].strip() or "、".join(job["skills"])
                    checks = (
                        (
                            await self.tools.invoke(
                                "jobs.screen", job=job["description"], facts=facts
                            )
                        )["items"]
                        if facts
                        else []
                    )
                    item["focus"] = (
                        list(dict.fromkeys(x["label"] for x in checks if x["label"] in SKILLS))[:3]
                        or job["skills"][:3]
                    )
        return dict(
            total=len(items),
            checked=result.get("found", len(result["rows"])),
            items=items,
            warnings=warnings,
        )
