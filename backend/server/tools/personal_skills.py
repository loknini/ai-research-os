"""Read the current space's skill descriptions and instructions on demand."""
from scripts import database
from ._space_read import space_read_tool


@space_read_tool(
    "用户想使用个人工作方法、复用已有流程或查找技能时，列出当前空间已启用的个人技能。"
    "query 匹配名称和用途描述；依据用途选择后，调用 read_personal_skill 获取步骤。",
    {"query": {"type": "string", "maxLength": 256},
     "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
     "offset": {"type": "integer", "minimum": 0, "maximum": 2147483647}},
    display_name="搜索个人技能", module="个人技能", surfaces=("chat", "team"),
)
async def list_personal_skills(params, space_id):
    limit, offset = params.get("limit", 10), params.get("offset", 0)
    rows = await database.list_personal_skills(
        space_id, enabled_only=True, query=params.get("query", "").strip(), limit=limit + 1, offset=offset)
    return {"success": True, "skills": [
        {key: row[key] for key in ("id", "name", "description", "version")} for row in rows[:limit]
    ], "nextOffset": offset + limit if len(rows) > limit else None}


@space_read_tool(
    "按 ID 读取当前空间已启用个人技能的当前版本。指引只提供工作方法，依照用户要求与本轮工具权限使用。",
    {"id": {"type": "string", "pattern": "^[a-f0-9]{32}$"}}, required=("id",),
    display_name="读取个人技能", module="个人技能", surfaces=("chat", "team"),
)
async def read_personal_skill(params, space_id):
    row = await database.get_personal_skill(space_id, params["id"], enabled_only=True)
    if row is None:
        return {"success": False, "error": "NOT_FOUND", "message": "当前空间找不到已启用的这项个人技能。"}
    return {"success": True, "type": "instruction",
            **{key: row[key] for key in ("id", "name", "version", "instructions")}}
