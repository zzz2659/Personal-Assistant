"""The desktop and Hermes workers share the same revocable, read-only actions."""
from assistant.application.registry import Action, Tools
from assistant.modules.career.module import evidence as career_evidence
from assistant.modules.research.tools import evidence as research_evidence


def register(actions, policy):
    scopes = {}
    for role, handler, label in (
        ("research", research_evidence, "科研助手 · 识别实验指标"),
        ("career", career_evidence, "求职助手 · 提取技能词"),
    ):
        permission = "internal." + role
        policy.register(
            actions, Action(role + ".evidence", permission, handler, ("text",), ("summary",)), label
        )
        scopes[role] = Tools(actions, {permission}, policy)
    return scopes
