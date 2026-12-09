"""Read-only access to the current space's paper and note libraries."""
from __future__ import annotations

from scripts import database
from ..services.paper_evidence import read_paper_evidence
from ._space_read import space_read_tool


_ID = {"type": "string", "minLength": 1, "maxLength": 2048}
_OFFSET = {"type": "integer", "minimum": 0, "maximum": 2147483647}
_SEARCH = {
    "query": {"type": "string", "maxLength": 256},
    "favorite": {"type": "boolean", "description": "true 只看收藏，false 只看未收藏，省略时包含两者。"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
    "offset": _OFFSET,
}


def _page(total, limit, offset):
    following = offset + limit
    return {"total": total, "limit": limit, "offset": offset,
            "nextOffset": following if following < total else None}


@space_read_tool(
    "列出或搜索当前空间已入库的论文；可按题名、摘要、作者或 arXiv ID 匹配，按收藏筛选，"
    "默认按加入时间从新到旧排序，sort=published 按发表时间排序。总数为匹配总数，nextOffset 用于翻页。",
    {**_SEARCH, "sort": {"enum": ["added", "published"], "default": "added"}},
    display_name="搜索论文库", module="论文", surfaces=("chat", "team"),
)
async def list_library_papers(params, space_id):
    limit, offset = params.get("limit", 20), params.get("offset", 0)
    sort = params.get("sort", "added")
    result = await database.list_library_paper_rows(
        space_id, query=params.get("query", "").strip(), favorite=params.get("favorite"),
        sort=sort, limit=limit, offset=offset)
    return {"success": True, "papers": result["papers"], "sort": sort,
            **_page(result["total"], limit, offset)}


@space_read_tool(
    "按当前论文库的记录 ID 阅读一篇论文。区分作者摘要、库内总结和已索引 PDF 的正文片段，"
    "正文证据提供页码、章节和片段 ID。limit、offset 以正文片段计数。",
    {"id": _ID, "limit": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
     "offset": _OFFSET}, required=("id",),
    display_name="阅读库内论文", module="论文", surfaces=("chat", "team"),
)
async def read_library_paper(params, space_id):
    limit, offset = params.get("limit", 3), params.get("offset", 0)
    paper, total = await read_paper_evidence(params["id"], space_id, limit, offset)
    if paper is None:
        return {"success": False, "error": "NOT_FOUND", "message": "当前空间没有这篇论文。"}
    return {"success": True, "paper": paper, **_page(total, limit, offset)}


@space_read_tool(
    "按关键词匹配当前空间知识笔记的标题和正文，返回标题及命中附近的摘录，"
    "可筛选收藏；省略关键词按最近更新列出。用 nextOffset 翻页。", _SEARCH,
    display_name="搜索笔记", module="知识库", surfaces=("chat", "team"),
)
async def search_library_notes(params, space_id):
    limit, offset = params.get("limit", 20), params.get("offset", 0)
    result = await database.search_library_note_rows(
        space_id, query=params.get("query", "").strip(), favorite=params.get("favorite"),
        limit=limit, offset=offset)
    return {"success": True, "notes": result["notes"], **_page(result["total"], limit, offset)}


@space_read_tool(
    "按当前知识笔记库的记录 ID 阅读原文。limit、offset、nextOffset 按正文字数计算。",
    {"id": _ID, "limit": {"type": "integer", "minimum": 1, "maximum": 4000, "default": 2400},
     "offset": _OFFSET}, required=("id",),
    display_name="阅读笔记", module="知识库", surfaces=("chat", "team"),
)
async def read_library_note(params, space_id):
    limit, offset = params.get("limit", 2400), params.get("offset", 0)
    note = await database.get_library_note_excerpt(params["id"], space_id, offset, limit)
    if note is None:
        return {"success": False, "error": "NOT_FOUND", "message": "当前空间没有这篇笔记。"}
    total = note.pop("total")
    note["excerptOffset"] = offset
    return {"success": True, "note": note, **_page(total, limit, offset)}
