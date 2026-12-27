"""A small, serializable program of approved operations. Validate before enqueuing and running."""
from assistant.contracts.ports import Failure

LABELS = {"source": "读取岗位", "filter": "简历匹配与去重", "profile": "匹配资料库", "focus": "生成面试重点"}
DEFAULT = list(LABELS)


def validate(steps):
    if steps is None:
        return DEFAULT.copy()
    if (
        not isinstance(steps, list)
        or not all(isinstance(x, str) and x in LABELS for x in steps)
        or len(set(steps)) != len(steps)
        or steps[:2] != ["source", "filter"]
    ):
        raise Failure("invalid")
    return list(steps)
