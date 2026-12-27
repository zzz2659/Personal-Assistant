import re
from assistant.contracts.ports import string


async def evidence(body):
    text = string(body.get("text"), 10000)
    facts = re.findall(
        r"(?:\d+(?:\.\d+)?\s*(?:%|ms|mm|例|帧|秒|倍)|\b(?:AUC|PSNR|SSIM|F1|Dice|MAE|RMSE|IoU)\b|对照组|消融|置信区间|基线)",
        text,
        re.I,
    )
    return dict(summary="待核验的指标与实验线索：" + ("、".join(dict.fromkeys(facts[:30])) or "材料中未检测到明确指标"))
