"""普通 Chat 的能力清单；注册工具不会自动获得聊天执行权限。"""
from __future__ import annotations

from typing import Any, Optional

from .. import skills_bridge, tool_registry


CHAT_TOOL_NAMES = frozenset({
    "get_stats", "create_note", "create_task", "create_project",
    "web_search", "arxiv_reader",
})


def get_chat_tools() -> list[dict[str, Any]]:
    """仅返回明确允许且当前可用的工具，包括已启用的搜索技能。"""
    tools = []
    for tool in tool_registry.get_tools():
        name = tool["function"]["name"]
        if name not in CHAT_TOOL_NAMES and not skills_bridge.is_external_skill(name):
            continue
        spec = tool_registry.get_spec(name)
        if spec is None or spec.policy != tool_registry.POLICY_DANGEROUS:
            tools.append(tool)
    return tools


def unavailable_chat_tool(name: str, *, expert_restricted: bool = False) -> dict[str, Any]:
    return {
        "success": False,
        "blocked": True,
        "status": "blocked",
        "error": "CHAT_TOOL_NOT_ALLOWED",
        "retryable": False,
        "message": (f"本会话专家未启用工具 {name}。可在聊天顶部的专家设置中调整可用工具；本次调用未执行。"
                    if expert_restricted else (
            f"工具 {name} 当前不在普通 Chat 的可用范围内。"
            "Chat 可以提供代码和解释；如需运行代码、修改文件或执行工作流，"
            "请进入[专家团队](/teams)配置并发起 Agent 任务。"
        )),
        "instruction": "本调用未执行。停止调用工具并直接回答；不得声称已运行代码或启动任务。",
    }


def execute_chat_tool(
    name: str, parameters: dict[str, Any], space_id: Optional[str] = None,
) -> dict[str, Any]:
    """执行前再次检查范围，防止模型、技能指引或旧会话越界。"""
    if name not in {tool["function"]["name"] for tool in get_chat_tools()}:
        return unavailable_chat_tool(name)
    # Chat 不创建审批任务。部署级强制审批覆盖仍由注册表拒绝处理。
    return tool_registry.execute(
        name, parameters, space_id=space_id, mode=tool_registry.MODE_AUTO,
    )
