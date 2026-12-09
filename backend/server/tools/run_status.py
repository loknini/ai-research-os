"""Read a verified run linked to the current conversation branch."""
from scripts import database

from ..services.skill_tool_context import active_skill_turn
from ..tool_registry import POLICY_SAFE, register_tool
from .core_tools import run_coro_sync


@register_tool(
    "read_run_status", display_name="读取委托进度", module="专家团队", surfaces=("chat",), policy=POLICY_SAFE,
    description="查询本对话分支发起的后台运行进度、失败原因、是否待审批及笔记交付状态。省略 runId 查看最近一次委托。",
    parameters={"type": "object", "properties": {"runId": {"type": "string", "minLength": 1}},
                "additionalProperties": False},
)
def read_run_status(params, space_id=None):
    requested = params.get("runId")
    if params.keys() - {"runId"} or ("runId" in params and (not isinstance(requested, str) or not requested.strip())):
        return {"success": False, "error": "INVALID_TOOL_ARGUMENTS", "message": "只接受可选的运行 ID。"}
    turn = active_skill_turn(space_id, "read_run_status")
    if not turn or not turn.chat_anchor:
        return {"success": False, "error": "NO_CHAT_CONTEXT", "message": "需要已保存的会话消息才能查询委托。"}

    async def lookup():
        run_id = await database.branch_run_id(turn.space_id, *turn.chat_anchor, requested)
        return await database.get_run_progress(turn.space_id, run_id) if run_id else None

    progress = run_coro_sync(lookup())
    if progress is None:
        return {"success": False, "error": "NOT_FOUND", "message": "当前会话分支找不到这项委托。"}
    return {"success": True, "run": progress}
