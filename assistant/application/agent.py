"""Deterministic desktop planner. A plan is data, never an executable action name."""
import re
from assistant.contracts.ports import Failure, string
from assistant.domains.career.applications import TOPICS
from assistant.application.career_skills import SKILLS

TOPIC_NAMES = ("综合推荐", *TOPICS)
ROUTES = (
    (
        r"招聘入口|招聘账号|账号管理|登录.*(?:公司|官网|招聘|BOSS)|(?:BOSS|官网|招聘).*登录",
        "career-accounts",
        "账号与登录",
        "/career#accounts",
    ),
    (r"面经|面试流程|面试计划|真题", SKILLS["research"], "面经与面试计划", "/career#research"),
    (r"模拟面试|语音面试|练习面试|面试复盘|复测", "career.interview", "语音面试与复盘", "/career"),
    (r"BOSS|打招呼|投递进度|回复草稿", SKILLS["boss"], "BOSS 与进度", "/career#boss"),
    (r"求职资料|个人总结|项目经历|资料库|自我介绍", SKILLS["profile"], "求职资料库", "/career#profile"),
    (r"填表|投递|网申|提交申请|上传简历", "career.apply", "逐岗核对与投递", "/career#apply"),
    (r"官网检索|官网搜索", SKILLS["internships"], "官网实习检索", "/career#internships"),
    (r"我的任务|任务管理|任务中心|管理记忆|我的记忆|记住", "agent", "任务与记忆", "/#tasks"),
)
WORKFLOWS = {"refresh": "查找实习并准备面试", "shortlist": "从本机岗位准备面试"}


class MainAgent:
    def __init__(self, memory):
        self.memory = memory

    async def plan(self, body):
        text = string(body.get("text"), 30000)
        explicit = text.startswith("/助手")
        text = text.removeprefix("/助手").strip()
        if not text.startswith("/聊天") and not re.search("不要|不用|取消|别帮|禁止|不想", text):
            if not re.search("登录|BOSS|投递|申请|填表|打招呼", text, re.I) and re.search(
                r"(找|查|搜|推荐|筛选|匹配|刷新|更新|检索|收集).{0,30}(实习|岗位|职位)|实习推荐|本机岗位|本地岗位", text
            ):
                name = "shortlist" if re.search("本地|本机|离线|缓存", text) else "refresh"
                term = next(
                    (
                        x
                        for x in TOPICS
                        if re.search(r"(?<![a-z])AI(?![a-z])" if x == "AI" else x, text, re.I)
                    ),
                    None,
                )
                if not term and re.search(r"3d|重建", text, re.I):
                    term = "三维重建"
                if not term and re.search("大模型|人工智能", text):
                    term = "AI"
                return dict(result=self.workflow(name, term or self.memory.topic()))
            for pattern, skill, label, path in ROUTES:
                if re.search(pattern, text, re.I):
                    return dict(result=dict(skill=skill, title=label, path=path))
        return dict(result=dict(skill="agent", title="任务与记忆", path="/#tasks") if explicit else None)

    @staticmethod
    def workflow(name, term):
        if not isinstance(name, str) or name not in WORKFLOWS or term not in TOPIC_NAMES:
            raise Failure("invalid")
        return dict(
            skill="workflow",
            name=name,
            term=term,
            title=WORKFLOWS[name],
            steps=(["官网实习检索"] if name == "refresh" else ["读取本机岗位"])
            + ["简历匹配与去重", "匹配资料库", "生成面试重点"],
            topics=TOPIC_NAMES,
        )
