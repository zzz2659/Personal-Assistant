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
    def __init__(self, openings, library, skills):
        self.openings, self.library, self.skills = openings, library, skills

    async def run(self, name, term, progress):
        steps = MainAgent.workflow(name, term)["steps"]
        progress(steps[0])
        refresh = name == "refresh"
        result = (await self.openings.invoke(dict(op="search" if refresh else "list", term=term)))[
            "result"
        ]
        progress(steps[1])
        candidates = [
            r
            for r in result["rows"]
            if not r["state"]
            and (not refresh or r["job_id"] in result["verified"])
            and re.search(ALIASES[term], r["title"] + " " + r["description"], re.I)
        ]
        rows = [r for r in candidates if not r["issues"]]
        progress(steps[2])
        library = (await self.library.invoke({"op": "list"}))["result"]
        sources = [
            x for x in library["rows"] if not x["stale"] and x["group"] in ("项目经历", "专业技能", "科研成果")
        ]
        progress(steps[3])
        items = []
        for job in rows:
            matches = sorted(
                ((sum(k.lower() in x["text"].lower() for k in job["skills"]), x) for x in sources),
                key=lambda p: -p[0],
            )
            matched = [x for score, x in matches if score][:2]
            facts = "\n".join(x["text"] for x in matched)[:8000].strip() or "、".join(job["skills"])
            checks = (
                (await self.skills.screen(dict(job=job["description"], facts=facts)))["items"]
                if facts
                else []
            )
            items.append(
                dict(
                    job_id=job["job_id"],
                    title=job["company"] + " · " + job["title"],
                    score=job["score"],
                    references=[x["id"] for x in matched],
                    focus=list(dict.fromkeys(x["label"] for x in checks if x["label"] in SKILLS))[
                        :3
                    ]
                    or job["skills"][:3],
                )
            )
        warnings = result.get("warnings", [])
        if not result["profile"]:
            warnings = [*warnings, "未设置投递简历，请导入 PDF 并核实出勤条件"]
        if len(candidates) > len(rows):
            warnings = [*warnings, f"{len(candidates)-len(rows)} 个岗位需核对条件或刷新，请查看「需核对」"]
        return dict(
            total=len(rows),
            checked=result.get("found", len(result["rows"])),
            items=items,
            warnings=warnings,
        )
