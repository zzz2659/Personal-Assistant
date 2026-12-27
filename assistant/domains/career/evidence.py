"""Conservative evidence extraction. A keyword alone never proves proficiency."""
import re

SKILLS = (
    "Java",
    "Python",
    "C++",
    "Go",
    "Golang",
    "JavaScript",
    "TypeScript",
    "SQL",
    "MySQL",
    "Redis",
    "Spring Boot",
    "Spring Cloud",
    "Spring",
    "Kafka",
    "Linux",
    "Docker",
    "Git",
    "PyTorch",
    "React",
    "Vue",
    "OpenCV",
    "CUDA",
    "LLM",
    "RAG",
    "NLP",
    "Agent",
    "机器学习",
    "深度学习",
    "算法",
    "数据结构",
    "计算机网络",
    "多线程",
    "并发",
    "分布式",
    "数据库",
    "微服务",
    "大模型",
    "自然语言处理",
    "数据分析",
)
CITIES = "北京|上海|广州|深圳|杭州|南京|苏州|成都|武汉|西安|沈阳|大连|无锡|天津|重庆|长沙|合肥|厦门|东莞|远程"
DAYS = r"(?:每周|一周|周出勤|周到岗)[^\n，。；,;]{0,10}?([1-7一二三四五六七])\s*[天日]"
MONTHS = r"(?:实习|持续|连续|至少)[^\n，。；,;]{0,7}?(\d{1,2}|[一二三四五六七八九十])\s*个?月"
NEGATIVE = r"未使用|不熟|没有|未接触|不了解|不会|未掌握|尚未|待学习|计划学习|无经验|仅了解|不具备|未上线|未参与"


def lines(text):
    return [s.strip() for s in re.split(r"[\n。；;]+", text) if s.strip()]


def skill_pattern(term):
    return r"(?<![a-zA-Z0-9])" + re.escape(term).replace(r"\ ", r"[\s-]?") + r"(?![a-zA-Z0-9])"


def number(value):
    return int(value) if value.isdigit() else "零一二三四五六七八九十".index(value)


def assess(resume, job):
    facts = lines(resume)
    items = []
    seen = set()

    def find(pattern):
        return next((s for s in facts if re.search(pattern, s, re.I)), "")

    def add(label, source, proof="", status="待确认", tip="补充可核实的具体经历"):
        key = (label, source)
        if key in seen:
            return
        seen.add(key)
        group = "加分项" if re.search("优先|加分|更佳", source) else "岗位条件"
        items.append(
            dict(
                label=label,
                source=source[:300],
                proof=proof[:300],
                status=status,
                tip=tip,
                group=group,
            )
        )

    for line in lines(re.sub(r"[，,](?=[^，,。；;\n]{1,40}(?:优先|加分|更佳))", "；", job)):
        start = len(items)
        for pattern, label in ((DAYS, "每周到岗"), (MONTHS, "实习时长")):
            if not (required := re.search(pattern, line)):
                continue
            evidence = find(pattern)
            status = "待确认"
            if (
                evidence
                and not re.search("不确定|不足|无法|预计|可能|不能|不到|曾经|[至到~–-][一二三四五六七八九十0-9]", evidence)
                and not re.search("以内|最多|不超过|[至到~–-][一二三四五六七八九十0-9]", line)
            ):
                actual = number(re.search(pattern, evidence)[1])
                needed = number(required[1])
                if actual >= needed and not re.search("最多|至多|不超过", evidence):
                    status = "符合"
                elif actual < needed and not re.search("至少|以上|不少于", evidence):
                    status = "不符合"
            add(label, line, evidence, status, "核实可承诺的出勤安排")
        if re.search("在读|在校|学籍", line):
            proof = find("在读|在校|学籍")
            add(
                "在读状态",
                line,
                proof,
                "符合" if proof and not re.search("非在|不在|已毕业|休学|无学籍", proof) else "待确认",
                "确认实习期间的学籍状态",
            )
        if re.search("本科|硕士|博士|研究生", line):
            proof = find("本科|硕士|博士|研究生")
            add("学历", line, proof, tip="核对学历层次及毕业时间")
        if re.search("城市|地点|" + CITIES, line):
            add("工作地点", line, find("意向城市|意向地点|可到岗城市|期望城市"), tip="确认可工作城市")
        if re.search(r"(?:立即|尽快|近期|\d+月|时间|日期).{0,6}(?:入职|到岗)|到岗时间", line):
            add("到岗时间", line, find("近期|到岗时间|入职时间|月.{0,5}到岗"), tip="确认最早到岗日期")
        if re.search("生产环境|生产上线|线上项目|上线经验", line):
            proof = find("生产环境|上线|模拟|仿真|测试环境")
            add("生产经历", line, proof, tip="区分模拟验证与真实上线，注明本人职责")
        for term in SKILLS:
            pattern = skill_pattern(term)
            if re.search(pattern, line, re.I):
                proof = find(pattern)
                status = "有线索" if proof and not re.search(NEGATIVE, proof) else "待确认"
                add(term, line, proof, status, "举例说明个人贡献和验证过程" if status == "有线索" else "核对实际使用经历")
        if len(items) == start and not re.fullmatch(r".{0,5}(职责|要求|描述|资格|条件)[：:]?", line):
            add("其他要求", line)
    return items or [
        dict(
            label="岗位内容", source=job[:300], proof="", group="岗位条件", status="待确认", tip="补充岗位职责和硬性要求"
        )
    ]
