"""Route a saved user message and hand requested work to a space-scoped team."""
from __future__ import annotations

import asyncio
import json
import re

from .. import db
from ..agents import runner, teams as agent_teams
from ..core.errors import APIError
from ..schemas import ChatTaskRoutingRequest
from ..tool_registry import tool_needs_approval
from . import task_routing
from .chat_experts import ExpertConfig
from .chat_tools import scoped_chat_tools
from .chat_retrieval import text_content
from .paper_dispatch import PaperClarification, requests_note_delivery, resolve_branch_papers, review_focus, unquoted_instruction
from .skill_evolution import allows_skill_save
from .skill_tool_context import previous_skill_id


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


async def _entity_contexts(space_id: str, reference_text: str, *, expect_papers: bool = False) -> dict[str, list[str]]:
    """Return the input kinds whose source records are available in this space."""
    titles = list(dict.fromkeys(re.findall(r"《([^《》\n]{1,300})》", reference_text)))
    contexts = {"generic": []}
    arxiv_ids = dict.fromkeys(re.findall(r"(?<![\w.])\d{4}\.\d{4,5}(?:v\d+)?(?![\w.])", reference_text, re.ASCII))
    if len(titles) > 20 or len(arxiv_ids) > 20:
        raise APIError("请将单次派发的资料限制在 20 份以内", code="TOO_MANY_SOURCES", status_code=422)
    if titles:
        contexts.update(await db.database.get_chat_sources_by_title(space_id, titles))
        if expect_papers and "papers" not in contexts:
            raise PaperClarification("有题名无法在当前论文库中唯一定位，请核对《完整题名》或提供 arXiv ID。")
    paper_ids = []
    for arxiv_id in arxiv_ids:
        paper = await db.database.get_paper_by_arxiv(arxiv_id, space_id)
        if paper:
            paper_ids.append(paper["id"])
    if expect_papers and len(paper_ids) != len(arxiv_ids):
        raise PaperClarification("有 arXiv ID 无法在当前论文库中定位，请核对后再派发。")
    if paper_ids and len(paper_ids) == len(arxiv_ids):
        contexts["papers"] = list(dict.fromkeys(contexts.get("papers", []) + paper_ids))
        if len(contexts["papers"]) > 20:
            raise APIError("一次派发最多可引用 20 篇论文", code="TOO_MANY_SOURCES", status_code=422)
    return contexts


async def _select_dispatch_team(space_id: str, team_id: str | None, text: str, task_title: str,
                                contexts: dict, focus: str) -> tuple[dict, str]:
    all_teams = await agent_teams.list_teams(space_id)
    eligible = [team for team in all_teams if team.get("workflowType") != "development"
                and any(kind in contexts for kind in team["acceptedContexts"])
                and ("papers" not in contexts or "papers" in team["acceptedContexts"])]
    # A title quoted as a source cannot designate the team that should execute the request.
    instructions = re.sub(r"《[^》]*》", "", text)
    named = [team for team in all_teams if team["name"].casefold() in instructions.casefold()]
    if not team_id and len(named) > 1:
        raise PaperClarification("消息中提到了多个专家团队，请指定一个负责执行的团队。")
    selected = team_id or (named[0]["id"] if named else None)
    match = task_routing.team_matching_focus(focus, eligible) if focus and not selected else None
    if selected:
        reason = "本次委托明确指定了该团队。"
    elif match:
        selected, phrase = match
        reason = f"团队接受论文输入，且其名称或说明中包含研读重点涉及的“{phrase}”。"
    elif "papers" in contexts:
        reason = "该团队接受论文输入，按论文研读任务类型匹配。"
    elif "notes" in contexts:
        reason = "该团队接受笔记输入，按知识整理任务类型匹配。"
    else:
        reason = "按委托中指定的工作类型匹配团队。"
    if not selected:
        selected = task_routing.select_task_team(f"{instructions}\n{task_title}", eligible)
        if not selected and ("papers" in contexts) != ("notes" in contexts):
            selected = "builtin-paper-review" if "papers" in contexts else "builtin-knowledge-synthesis"
    team = next((team for team in eligible if team["id"] == selected), None)
    if selected and team is None:
        raise APIError("当前空间或任务输入不能使用该团队", code="INCOMPATIBLE_TEAM", status_code=422)
    validated, _ = agent_teams.validate_team(team or _research_assistant())
    if team is None:
        reason = "使用接受通用任务的默认研究分析师。"
    return validated, reason


async def _prepare_dispatch(space_id: str, request: ChatTaskRoutingRequest, decision: dict,
                            text: str, project: dict | None, task: dict | None) -> tuple[dict, dict]:
    if task_routing.excludes_workspace_sources(text):
        raise PaperClarification("本轮已限制资料来源。请在对话中提供要研读的材料。")
    variables = {"project": project["name"]} if project else {}
    if task:
        variables["task"] = await _task_context(space_id, task)

    metadata = await db.database.get_conversation_settings(request.conversationId, space_id)
    expert = ((metadata or {}).get("expert") or {}).get("config") or {}
    schemas, _ = scoped_chat_tools(ExpertConfig.from_snapshot(expert).toolNames)
    allowed = {item["function"]["name"] for item in schemas}
    note_requested = requests_note_delivery(text)
    if note_requested and ("create_note" not in allowed or tool_needs_approval("create_note")[0]):
        raise PaperClarification("当前会话未获自动保存笔记的权限。可以改为仅研读，然后从运行历史手动保存。")

    if request.paperId:
        if not await db.database.get_library_paper_row(request.paperId, space_id, 1):
            raise PaperClarification("所选论文已不可用。请重新检索论文或提供其他题名。")
        referred = [request.paperId]
    else:
        referred = await resolve_branch_papers(space_id, request.conversationId, request.messageId, text, allowed)
    # Current instructions take precedence over titles mentioned in the older task description.
    instruction = unquoted_instruction(text)
    expect_papers = bool(re.search(r"论文|文献|arxiv|paper\b", instruction, re.I))
    contexts = await _entity_contexts(space_id, text, expect_papers=expect_papers)
    if referred:
        contexts["papers"] = list(dict.fromkeys(contexts.get("papers", []) + referred))
    paper_work = expect_papers or "研读" in instruction
    if paper_work and len(contexts) == 1 and re.search(r"《|研读|arxiv|\d{4}\.\d{4,5}", text, re.I):
        raise PaperClarification("请用《完整题名》或 arXiv ID 指定当前空间中要研读的论文。")
    if not referred and len(contexts) == 1 and task:
        contexts = await _entity_contexts(space_id, f"{task['title']}\n{task.get('description') or ''}")
    if "papers" in contexts and (focus := review_focus(text)):
        variables["reviewFocus"] = focus
        decision["reviewFocus"] = focus
    if project:
        contexts["software_project"] = [project["id"]]
    team, reason = await _select_dispatch_team(
        space_id, request.teamId, text, task["title"] if task else "", contexts, variables.get("reviewFocus", ""))
    kind = next(kind for kind in ("papers", "notes", "software_project", "generic")
                if kind in contexts and kind in team["acceptedContexts"])
    reader = {"papers": "read_library_paper", "notes": "read_library_note"}.get(kind)
    if reader and (reader not in allowed or tool_needs_approval(reader)[0]):
        raise PaperClarification("当前会话未获读取所选资料正文的权限，请调整会话专家设置或选择其他材料。")
    context = await agent_teams.resolve_input_context(
        {"kind": kind, "entityIds": contexts[kind], "variables": variables}, space_id)
    if kind == "papers":
        decision["papers"] = [{"id": paper["id"], "title": paper["title"]} for paper in context["entities"]]
    decision["teamReason"] = reason
    if note_requested:
        decision["noteRequested"] = True
        for node in team["nodes"]:
            # The delivery worker writes the final output once, after the run finishes.
            node["allowedTools"] = [name for name in node.get("allowedTools", []) if name != "create_note"]
    return team, context


async def route_saved_message(req: ChatTaskRoutingRequest, space_id: str) -> dict:
    key = (space_id, req.conversationId, req.messageId)
    message = await db.database.get_chat_routing_message(*key)
    if not message or message["role"] != "user":
        raise APIError("找不到这个会话中的用户消息", code="NOT_FOUND", status_code=404)
    previous = message["metadata"].get("taskRouting")
    resolving = req.mode != "auto" or req.projectId is not None or req.paperId is not None
    if previous and (previous["kind"] != "clarify" or not resolving):
        return await runner.apply_chat_task_route(*key, previous) if previous.get("runId") else previous
    if req.paperId and (not previous or previous.get("clarificationType") != "paper" or not any(
            p["id"] == req.paperId for p in previous.get("paperCandidates", []))):
        raise APIError("请选择本条委托提供的候选论文。", code="INVALID_PAPER_CHOICE", status_code=422)

    text = text_content(message["content"]).strip()
    metadata = message.get("metadata") or {}
    uses_chat_source = metadata.get("skill") or metadata.get("attachments") or isinstance(message["content"], list)
    skill_focus = False
    if (req.mode == "auto" and not uses_chat_source and message.get("parentId")
            and allows_skill_save(text, has_focus=True) and not allows_skill_save(text)):
        previous = await previous_skill_id(space_id, req.conversationId, message["parentId"])
        skill_focus = bool(previous and await db.database.get_personal_skill(space_id, previous, enabled_only=True))
    if req.mode == "chat" or (req.mode == "auto" and (
        uses_chat_source or not text or task_routing.is_plain_chat(text, skill_focus=skill_focus)
    )):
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
            except PaperClarification as exc:
                return await runner.apply_chat_task_route(*key, {
                    "kind": "clarify", "clarificationType": "paper", "message": str(exc),
                    "paperCandidates": exc.candidates,
                }, resolve_clarification=resolving)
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
