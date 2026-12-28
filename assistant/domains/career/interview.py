"""State transitions and evidence-based local prompts for spoken and typed interviews."""
import re
from assistant.contracts.ports import Failure, integer, string
from .evidence import lines, assess, SKILLS


def prepare(resume, job, mode, round_name, minutes):
    if mode not in ("practice", "strict") or round_name not in ("技术面", "项目面", "综合面"):
        raise Failure("invalid")
    if not lines(resume) or not lines(job):
        raise Failure("invalid")
    return dict(
        phase="ready",
        mode=mode,
        round=round_name,
        minutes=integer(minutes, 5, 90),
        items=assess(resume, job),
        turns=[],
        parent=None,
    )


def question(label, text, source, variant):
    return dict(label=label, text=text, source=source, variant=variant, author="本机自拟")


def start(item):
    data = item["data"]
    data["phase"] = "active"
    resume = item["resume"]["text"]
    entries = data["items"]
    target = next(
        (x for x in entries if x["label"] in SKILLS and x["proof"]),
        next((x for x in entries if x["label"] in SKILLS), entries[0]),
    )
    project = next(
        (x for x in lines(resume) if re.search("模拟|仿真|负责|实现|项目|开发", x)), lines(resume)[0]
    )
    point = target["label"] if target["label"] in SKILLS else item["job"]["name"][:45]
    gap = next((x for x in entries if x["status"] in ("不符合", "待确认")), target)
    context = f"岗位 · {target['source'][:140]}\n简历 · {project[:160]}"
    lead = {"技术面": "介绍关键实现", "项目面": "说明自己负责的模块", "综合面": "说明这段经历为何适合这个岗位"}[data["round"]]
    data["turns"] = [
        question(
            "项目经历",
            f"针对「{point}」，请结合简历中的「{project[:65]}」{lead}。哪些工作是你独立完成的？",
            context,
            "如果把团队已有部分去掉，你能独立演示哪一段？用什么证据说明？",
        ),
        question("回答追问", "", context, "如果进入真实环境，你打算如何验证结果，并在失败时回退？"),
        question(
            "方案取舍", f"围绕「{point}」，你考虑过哪些替代方案？请用一个具体约束解释最终选择。", context, "资源预算减半时，原方案的哪个假设会先失效？如何验证？"
        ),
        question(
            "岗位验证",
            f"回到岗位要求「{gap['source'][:90]}」。你能用什么事实证明满足要求？如果还存在差距，你会怎样确认或补足？",
            f"岗位 · {gap['source']}\n简历 · " + (gap["proof"] or "尚无直接证据"),
            "如果面试官要求现场核实这条条件，你能展示什么？哪些事情暂时不能承诺？",
        ),
    ]


def feedback(turn):
    answer = turn["answer"]
    checks = [
        ("项目证据", r"我负责|我实现|我设计|我写|我独立|我完成|我用|本人", "说明由你完成的具体改动，并区分团队工作"),
        ("推理取舍", r"因为|相比|代价|权衡|选择|而非|放弃|考虑到", "说出一个备选方案和没有采用它的原因"),
        ("技术验证", r"验证|测试|对照|复现|日志|监控|压测|实验", "给出检查方法、结果和一个失败边界"),
        ("表达结构", r"首先|然后|最后|因此|结果|第一|第二|具体|最终", "先给结论，再用任务、行动和结果展开"),
    ]
    evidence = []
    missing = []
    for label, pattern, tip in checks:
        hit = re.search(pattern, answer)
        if hit:
            evidence.append(f"{label}线索「{answer[max(0,hit.start()-6):hit.end()+12]}」")
        else:
            missing.append(tip)
    if re.search("模拟|仿真", turn["source"] + answer):
        missing.insert(0, "明确模拟环境、覆盖范围和未验证的线上风险")
    if turn["label"] == "岗位验证":
        missing.insert(0, "明确已满足的条件、尚待确认的事实和核对时间")
    return dict(
        evidence="；".join(evidence) or "尚未识别到明确的结构线索",
        action="。".join(missing[:2]) or "补一个反例，说明结论的适用范围",
        reference=f"围绕“{answer[:38]}”，依次补全「我的职责 → 选择依据 → 如何验证 → 尚未验证」。只引用可以核实的结果。",
        standard="能说明个人贡献、一个取舍和可复查的验证依据。技术正确性需单独核实。",
    )


def advance(item, body):
    data = item["data"]
    op = body.get("op")
    phase = data["phase"]
    if phase == "ready" and op == "start":
        start(item)
    elif phase == "active" and op == "pause":
        data["phase"] = "paused"
    elif phase == "paused" and op == "resume":
        data["phase"] = "active"
    elif phase in ("active", "paused") and op == "finish":
        data["phase"] = "done"
    elif phase == "active" and op == "answer":
        turns = data["turns"]
        index = integer(body.get("index"), 0, len(turns) - 1)
        if index != next((i for i, t in enumerate(turns) if "answer" not in t), None):
            raise Failure("conflict")
        turn = turns[index]
        turn["answer"] = answer = string(body.get("answer"), 4000)
        if body.get("spoken") is True:
            turn["spoken"] = True
        turn["feedback"] = feedback(turn)
        if index == 0 and len(turns) > 1:
            follow = turns[1]
            focus = (
                "模拟测试覆盖了哪些场景？请说明一个尚未验证的生产风险。"
                if re.search("模拟|仿真", answer + turn["source"])
                else "请选一个具体的失败案例，你如何定位原因并验证修复？"
            )
            if not re.search("模拟|仿真", answer):
                if re.search(r"性能|耗时|延迟|提速|优化|吞吐|加速", answer):
                    focus = "你是如何选择对照方案的？请给出一次测量结果，并说明怎样排除其他因素的影响。"
                elif re.search(r"模型|训练|数据集|精度|准确率", answer):
                    focus = "你怎样划分训练和验证数据？能举一个模型判断失误的例子吗？"
                elif re.search(r"数据库|缓存|订单|并发", answer):
                    focus = "如果两个请求同时修改同一条记录，怎样保证结果正确？你做过什么验证？"
            follow["source"] += "\n首答 · " + answer[:140]
            excerpt = answer[:60]
            follow["text"] = f"你提到「{excerpt}」。{focus}"
        if index + 1 == len(turns):
            data["phase"] = "done"
    else:
        raise Failure("conflict")


def retest(item, index):
    data = item["data"]
    if data["phase"] != "done":
        raise Failure("conflict")
    t = data["turns"][integer(index, 0, len(data["turns"]) - 1)]
    if "answer" not in t:
        raise Failure("invalid")
    return dict(
        phase="active",
        mode=data["mode"],
        round=data["round"],
        minutes=5,
        job_id=data.get("job_id"),
        company=data.get("company"),
        items=data["items"],
        parent=dict(id=item["id"], index=index, answer=t["answer"], action=t["feedback"]["action"]),
        turns=[question("变式复测", t["variant"], t["source"], "换一个失败条件，重新说明你的判断依据和验证步骤。")],
    )


def report(item):
    data = item["data"]
    if data["phase"] != "done":
        raise Failure("conflict")

    def quote(text):
        return "\n".join("    " + line for line in str(text).splitlines())

    parts = [
        f"# 模拟面试复盘 · 场次 {item['id']}",
        quote(item["job"]["name"]),
        f"{item['created']} UTC · {data['round']} · 计划 {data['minutes']} 分钟 · 自拟题",
        f"岗位版本 {item['job']['id']} · 简历版本 {item['resume']['id']}",
        quote(item["resume"]["name"]),
    ]
    if data.get("job_id"):
        parts.append(quote(data["company"] + " · " + data["job_id"]))
    if data.get("call"):
        mode = "电话面试" if data["call"] == "phone" else "视频面试"
        parts.append(f"{mode} · {data['seconds']} 秒 · 自动转写可能有误")
    if parent := data["parent"]:
        parts.extend(
            [
                f"复测来源 · 场次 {parent['id']} Q{parent['index']+1}",
                quote(parent["answer"]),
                quote(parent["action"]),
            ]
        )
    parts.append("## 一分钟回顾")
    answered = [(i, t) for i, t in enumerate(data["turns"], 1) if "answer" in t]
    count = (
        f"已记录 {len(answered)} 轮对话"
        if data.get("call")
        else f"已完成 {len(answered)} / {len(data['turns'])} 题"
    )
    parts.append(count + "。以下线索来自本机规则，不能代替技术核验。")
    if answered:
        i, t = max(answered, key=lambda pair: pair[1]["feedback"]["evidence"].count("线索「"))
        parts.extend([f"Q{i} · 表达线索", quote(t["feedback"]["evidence"])])
        i, t = min(answered, key=lambda pair: pair[1]["feedback"]["evidence"].count("线索「"))
        parts.extend([f"建议先复测 Q{i}", quote(t["feedback"]["action"]), quote(t["variant"])])
    parts.append("## 岗位核对")
    for row in data["items"]:
        parts.append(
            quote(f"{row['label']} · {row['status']} · {row['source']}\n{row['proof'] or '无直接证据'}")
        )
    parts.append("## 逐题复盘")
    for n, t in enumerate(data["turns"], 1):
        parts.extend(
            [
                f"### Q{n} · {t['label']}",
                quote(t["author"]),
                quote(t["text"] or "未覆盖"),
                "依据",
                quote(t["source"]),
            ]
        )
        if "answer" not in t:
            parts.append("未作答" if t["text"] else "未覆盖")
            continue
        f = t["feedback"]
        parts.extend(
            [
                "原答 · 语音转写（可校对）" if t.get("spoken") else "原答",
                quote(t["answer"]),
                "结构线索",
                quote(f["evidence"]),
                "下一步",
                quote(f["action"]),
                "表达框架",
                quote(f["reference"]),
                "变式题",
                quote(t["variant"]),
                "通过标准",
                quote(f["standard"]),
            ]
        )
        if "comment" in t:
            parts.extend(["模型建议（需核实）", quote(t["reviewer"]), quote(t["comment"])])
    if data.get("closing"):
        parts.extend(["## 面试官最后发言", quote(data["closing"])])
    return "\n\n".join(parts) + "\n"
