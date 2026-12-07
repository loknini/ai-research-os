"""Route a saved user message and hand requested work to a space-scoped team."""
from __future__ import annotations

import asyncio
import json
import re

from .. import db
from ..agents import runner, teams as agent_teams
from ..core.errors import APIError
from ..schemas import ChatTaskRoutingRequest
from . import task_routing
from .chat_retrieval import text_content


def _research_assistant() -> dict:
    role = next(role for role in agent_teams.list_builtin_role_templates()
                if role["id"] == "builtin-role-analyst")
    return {
        "id": role["id"], "name": role["name"], "schemaVersion": 1,
        "acceptedContexts": ["generic"], "approvalMode": "manual", "maxConcurrency": 1,
        "nodes": [{**role, "position": {"x": 0, "y": 0}}], "edges": [], "outputNodeId": role["id"],
    }


async def _task_context(space_id: str, task: dict) -> dict:
    history = await db.database.get_chat_task_history(space_id, task["id"])
    context = {
        "id": task["id"], "title": task["title"], "description": (task.get("description") or "")[:6000],
        "recentInstructions": [text_content(item["content"])[:2000] for item in history],
    }
    run_id = next((item["runId"] for item in reversed(history) if item.get("runId")), None)
    run = await db.database.get_agent_run(run_id, space_id) if run_id else None
    if run:
        last = {"id": run["id"], "status": run["status"]}
        output_id = (run.get("teamSnapshot") or {}).get("outputNodeId")
        output = (run.get("resultSummary") or {}).get(output_id) or {}
        if run["status"] == "completed" and output:
            value = output.get("structured") if output.get("structured") is not None else output.get("text", "")
            last["output"] = (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))[:6000]
        context["previousRun"] = last
    return context


async def _entity_contexts(space_id: str, reference_text: str) -> dict[str, list[str]]:
    """Return the input kinds whose source records are available in this space."""
    titles = list(dict.fromkeys(re.findall(r"《([^《》\n]{1,300})》", reference_text)))
    contexts = {"generic": []}
    arxiv_ids = dict.fromkeys(re.findall(r"(?<![\w.])\d{4}\.\d{4,5}(?:v\d+)?(?![\w.])", reference_text, re.ASCII))
    if len(titles) > 20 or len(arxiv_ids) > 20:
        raise APIError("请将单次派发的资料限制在 20 份以内", code="TOO_MANY_SOURCES", status_code=422)
    if titles:
        contexts.update(await db.database.get_chat_sources_by_title(space_id, titles))
    paper_ids = []
    for arxiv_id in arxiv_ids:
        paper = await db.database.get_paper_by_arxiv(arxiv_id, space_id)
        if paper:
            paper_ids.append(paper["id"])
    if paper_ids and len(paper_ids) == len(arxiv_ids):
        contexts["papers"] = list(dict.fromkeys(contexts.get("papers", []) + paper_ids))
        if len(contexts["papers"]) > 20:
            raise APIError("一次派发最多可引用 20 篇论文", code="TOO_MANY_SOURCES", status_code=422)
    return contexts


async def _prepare_dispatch(space_id: str, request: ChatTaskRoutingRequest, decision: dict,
                            text: str, project: dict | None, task: dict | None) -> tuple[dict, dict]:
    variables = {"project": project["name"]} if project else {}
    if task:
        variables["task"] = await _task_context(space_id, task)
    reference_text = text if not task else f"{task['title']}\n{task.get('description') or ''}\n{text}"
    contexts = await _entity_contexts(space_id, reference_text)
    if project:
        contexts["software_project"] = [project["id"]]
    teams = [team for team in await agent_teams.list_teams(space_id)
             if team.get("workflowType") != "development"
             and any(kind in contexts for kind in team["acceptedContexts"])]
    selected_id = request.teamId or task_routing.select_task_team(
        f"{decision['taskTitle']}\n{text}", teams)
    if not selected_id and ("papers" in contexts) != ("notes" in contexts):
        selected_id = "builtin-paper-review" if "papers" in contexts else "builtin-knowledge-synthesis"
    team = next((item for item in teams if item["id"] == selected_id), None)
    if selected_id and team is None:
        raise APIError("当前空间或任务输入不能使用该团队", code="INCOMPATIBLE_TEAM", status_code=422)
    team, _ = agent_teams.validate_team(team or _research_assistant())
    kind = next(kind for kind in ("papers", "notes", "software_project", "generic")
                if kind in contexts and kind in team["acceptedContexts"])
    context = await agent_teams.resolve_input_context(
        {"kind": kind, "entityIds": contexts[kind], "variables": variables}, space_id)
    return team, context


async def route_saved_message(req: ChatTaskRoutingRequest, space_id: str) -> dict:
    key = (space_id, req.conversationId, req.messageId)
    message = await db.database.get_chat_routing_message(*key)
    if not message or message["role"] != "user":
        raise APIError("找不到这个会话中的用户消息", code="NOT_FOUND", status_code=404)
    previous = message["metadata"].get("taskRouting")
    resolving = req.mode != "auto" or req.projectId is not None
    if previous and (previous["kind"] != "clarify" or not resolving):
        return await runner.apply_chat_task_route(*key, previous) if previous.get("runId") else previous

    text = text_content(message["content"]).strip()
    metadata = message.get("metadata") or {}
    uses_chat_source = metadata.get("skill") or metadata.get("attachments") or isinstance(message["content"], list)
    if req.mode == "chat" or (req.mode == "auto" and (uses_chat_source or not text or task_routing.is_plain_chat(text))):
        return await runner.apply_chat_task_route(
            *key, {"kind": "chat", "message": "", "chatOnly": req.mode == "chat"}, resolve_clarification=resolving)
    if not text:
        raise APIError("请说明任务要求", code="EMPTY_TASK", status_code=422)
    (tasks, projects), prior = await asyncio.gather(
        db.database.get_chat_routing_catalog(space_id), db.database.get_prior_chat_task_route(*key))
    if req.projectId and not any(project["id"] == req.projectId for project in projects):
        raise APIError("找不到可用项目", code="NOT_FOUND", status_code=404)
    if req.taskId and not any(task["id"] == req.taskId for task in tasks):
        raise APIError("找不到待处理的任务", code="NOT_FOUND", status_code=404)
    choice = await task_routing.decide_task_route(
        text, tasks=tasks, projects=projects, prior_task_id=prior.get("taskId") if prior else None,
        mode=req.mode, task_id=req.taskId, project_id=req.projectId)
    decision = {"kind": choice["intent"], "message": choice["message"]}
    requirement = team = context = None
    if choice["intent"] == "clarify":
        if choice.get("projectId") or req.projectId:
            decision["projectId"] = choice.get("projectId") or req.projectId
        project_names = {p["id"]: p["name"] for p in projects}
        decision["candidates"] = [
            {**task, "projectName": project_names.get(task.get("projectId"))}
            for task in choice["candidates"]
        ]
        if choice.get("projectCandidates"):
            decision["projectCandidates"] = choice["projectCandidates"]
    if choice["intent"] in {"new", "existing"}:
        decision.update(taskId=choice["taskId"], taskTitle=choice["title"], projectId=choice["projectId"])
        task = None
        if decision["kind"] == "existing":
            task = await db.database.get_task_by_id(decision["taskId"], space_id)
            if not task or (req.projectId and req.projectId != task["projectId"]):
                raise APIError("目标任务与所选项目不匹配", code="TASK_CHANGED", status_code=409)
            decision.update(taskTitle=task["title"], projectId=task["projectId"])
        project = next((p for p in projects if p["id"] == decision["projectId"]), None)
        if project:
            decision["projectName"] = project["name"]
        action = "已新建任务" if decision["kind"] == "new" else "已关联任务"
        decision["message"] = action
        should_dispatch = req.dispatch if req.dispatch is not None else choice["dispatch"]
        if should_dispatch:
            try:
                team, context = await _prepare_dispatch(space_id, req, decision, text, project, task)
            except agent_teams.TeamValidationError as exc:
                raise APIError(str(exc), code="INVALID_TEAM_CONTEXT", status_code=422) from exc
            decision.update(teamId=team["id"], teamName=team["name"])
            decision["message"] = f"{action}，已派给{team['name']}"
            requirement = text
    try:
        return await runner.apply_chat_task_route(
            *key, decision, team_snapshot=team, input_context=context, requirement=requirement,
            resolve_clarification=resolving)
    except ValueError as exc:
        raise APIError(str(exc), code="ROUTING_CONFLICT", status_code=409) from exc
