"""模型工具调用的参数校验以及 OpenAI 兼容的结果消息。"""
import json
from typing import Any


def parse_tool_arguments(raw: Any) -> dict | None:
    """接受参数对象或编码该对象的 JSON；None 表示调用无效，{} 是合法的无参调用。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            return None
    return raw if isinstance(raw, dict) else None


def invalid_tool_arguments() -> dict:
    return {
        "success": False,
        "error": "INVALID_TOOL_ARGUMENTS",
        "message": "工具参数必须是 JSON 对象，无参数时请发送 {}。本次调用未执行。",
    }


def tool_response_messages(assistant_text: str, results: list[tuple[dict, dict]]) -> list[dict]:
    """按调用顺序配对结果，保留被拒绝的参数原文供模型纠正。"""
    calls = []
    replies = []
    for call, result in results:
        call_id = call.get("id", "")
        arguments = call.get("arguments")
        calls.append({
            "id": call_id,
            "type": "function",
            "function": {
                "name": call.get("name") or "",
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False),
            },
        })
        replies.append({"role": "tool", "tool_call_id": call_id, "content": json.dumps(result, ensure_ascii=False)})
    return [{"role": "assistant", "content": assistant_text, "tool_calls": calls}, *replies]
