"""Register a schema-validated read on the current workspace."""
from functools import wraps

from jsonschema import Draft7Validator

from scripts import database
from ..tool_registry import POLICY_SAFE, register_tool
from .core_tools import run_coro_sync


def space_read_tool(description, properties, required=(), *, display_name, module, surfaces=("team",)):
    schema = {"type": "object", "properties": properties, "required": list(required),
              "additionalProperties": False}
    validator = Draft7Validator(schema)

    def decorate(query):
        @register_tool(query.__name__, description=description, parameters=schema, policy=POLICY_SAFE,
                       display_name=display_name, module=module, surfaces=surfaces)
        @wraps(query)
        def handler(params, space_id=None):
            if not validator.is_valid(params):
                return {"success": False, "error": "INVALID_TOOL_ARGUMENTS",
                        "message": "参数与该工具声明的字段、类型或范围不符。"}
            return run_coro_sync(query(params, space_id if space_id is not None else database.DEFAULT_SPACE))
        return handler
    return decorate
