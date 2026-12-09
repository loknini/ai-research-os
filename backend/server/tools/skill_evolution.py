"""Tools for comparing, reusing and revising personal workflows."""
from jsonschema import Draft7Validator

from ..services import skill_evolution
from ..services.skill_tool_context import active_skill_turn
from ..tool_registry import POLICY_SAFE, POLICY_SENSITIVE, register_tool
from .core_tools import run_coro_sync


def _evolution_tool(name, display_name, description, properties, required, policy, operation):
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    validator = Draft7Validator(schema)

    @register_tool(name, description=description, parameters=schema, policy=policy,
                   display_name=display_name, module="个人技能", surfaces=("chat", "team"))
    def handler(params, space_id=None):
        turn = active_skill_turn(space_id, name)
        if turn is None:
            return {"success": False, "error": "SKILL_TURN_REQUIRED", "blocked": True,
                    "message": "请在当前空间的聊天或 Agent 任务内使用个人技能评估与保存。"}
        if not validator.is_valid(params):
            return {"success": False, "error": "INVALID_TOOL_ARGUMENTS", "message": "参数与工具声明不符。"}
        return run_coro_sync(operation(turn, **params))


def _text(maximum):
    return {"type": "string", "minLength": 1, "maxLength": maximum}


_evolution_tool(
    "assess_skill_change", "评估技能复用与修改", "比较拟议研究方法与当前空间已有个人技能和可用能力，返回候选及版本供选择，不写库。"
    "name 是拟议名称，description 说明何时使用，instructions 是方法步骤或拟新增的步骤。",
    {"name": _text(80), "description": _text(512), "instructions": _text(16000)},
    ["name", "description", "instructions"], POLICY_SAFE, skill_evolution.assess_skill_change,
)
_evolution_tool(
    "save_personal_skill", "保存个人技能变更", "基于本轮评估和用户明确请求选择复用、扩展或新建。复用与扩展填写候选的 targetId、"
    "expectedVersion。rationale 说明用途异同。扩展默认追加；要改写请先读取当前版本，再给出完整 replacementInstructions。",
    {"action": {"enum": ["reuse", "extend", "create"]},
     "targetId": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
     "expectedVersion": {"type": "integer", "minimum": 1}, "rationale": _text(1024),
     "replacementInstructions": _text(16000)},
    ["action"], POLICY_SENSITIVE, skill_evolution.save_personal_skill,
)
