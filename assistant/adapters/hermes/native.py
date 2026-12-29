"""Loaded only inside the dedicated model process, after Hermes home is set."""
import json
from threading import Lock

from agent.subagent_lifecycle import (
    SubagentLaunchRequest,
    SubagentLifecycleService,
    SubagentState,
    get_active_subagent_parent,
)
from tools.registry import registry

from assistant.adapters.storage.career_tools import Records
from assistant.application.registry import Registry, ToolPolicy
from assistant.application.specialists import CareerAgent, ResearchAgent
from assistant.contracts.ports import Failure
from assistant.modules.evidence import register

ROLES = {"career": CareerAgent(), "research": ResearchAgent()}


def _handler(scope, role):
    async def evidence(args):
        try:
            return json.dumps(await scope.invoke(role + ".evidence", **args), ensure_ascii=False)
        except Failure:
            return json.dumps({"error": "工具已停用或输入无效。"}, ensure_ascii=False)

    return evidence


def _delegate(args):
    parent = get_active_subagent_parent()
    role = args.get("domain")
    if not hasattr(parent, "personal_turn") or role not in ROLES:
        return json.dumps({"error": "未授权的委派。"}, ensure_ascii=False)
    try:
        return json.dumps(
            {"summary": parent.personal_turn.launch(parent, role, ROLES[role].role)},
            ensure_ascii=False,
        )
    except Exception:
        return json.dumps({"error": "委派未完成，请仅依据已提供的材料回答。"}, ensure_ascii=False)


def install(folder):
    policy = ToolPolicy(Records(folder, "disabled-tools"))
    for role, scope in register(Registry(), policy).items():
        name = role + "_evidence"
        registry.register(
            name=name,
            toolset="personal_" + role,
            is_async=True,
            strict_args=True,
            schema=dict(
                name=name,
                description=policy.tools[role + ".evidence"] + "，仅处理本轮提供的文字。",
                parameters=dict(
                    type="object",
                    properties={"text": dict(type="string", maxLength=10000)},
                    required=["text"],
                    additionalProperties=False,
                ),
            ),
            handler=_handler(scope, role),
        )
    registry.register(
        name="personal_delegate",
        toolset="personal_team",
        strict_args=True,
        schema=dict(
            name="personal_delegate",
            description="把本轮用户输入交给独立的求职或科研助手复核，每个领域限一次。",
            parameters=dict(
                type="object",
                properties={"domain": dict(type="string", enum=list(ROLES))},
                required=["domain"],
                additionalProperties=False,
            ),
        ),
        handler=_delegate,
    )
    return policy


class Turn:
    def __init__(self, policy, text, role, local):
        self.role = role
        self.policy, self.text = policy, text
        self.used = set()
        self.lock = Lock()
        disabled = policy.disabled()
        self.roles = {
            key
            for key in ROLES
            if local and role in ("chat", key) and key + ".evidence" not in disabled
        }
        self.toolsets = ["personal_" + key for key in sorted(self.roles)]
        self.names = {key + "_evidence" for key in self.roles}
        if role == "chat" and self.roles:
            self.toolsets.append("personal_team")
            self.names.add("personal_delegate")

    def launch(self, parent, role, instruction):
        with self.lock:
            if role in self.used or role not in ROLES:
                raise Failure("forbidden")
            if role not in self.roles and self.role != role:
                raise Failure("forbidden")
            if role in self.roles and role + ".evidence" in self.policy.disabled():
                raise Failure("forbidden")
            self.used.add(role)
        # Empty allowed_toolsets inherits the parent. Only a tool-free specialist
        # parent may launch that way. The chat parent never delegates its own tool.
        if not self.roles and parent.enabled_toolsets:
            raise Failure("forbidden")
        service = SubagentLifecycleService(lambda: parent)
        handle = service.launch(
            SubagentLaunchRequest(
                goal="只分析本轮材料，不能执行外部操作。请用中文回答。\n" + self.text,
                context=instruction,
                model=parent.model,
                allowed_toolsets=("personal_" + role,) if self.roles else None,
            )
        )
        terminal = service.wait(handle, timeout_seconds=90)
        if not terminal.completed:
            service.cancel(handle, reason="本轮超时")
            raise Failure("timeout")
        result = service.result(handle)
        if result.terminal_state != SubagentState.SUCCEEDED or not result.summary:
            raise Failure("unknown")
        return result.summary
