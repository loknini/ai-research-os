import asyncio

import pytest

from backend.server.services import task_routing
from backend.server.services.paper_dispatch import requests_note_delivery


pytestmark = [pytest.mark.fast, pytest.mark.core]
SPACE = "paper-delegation"
HEADERS = {"X-Space-Key": SPACE}
WORK = "把刚才第二篇论文交给合适的团队研读，重点看弱标签怎么用，完成后记到我的笔记里。"


@pytest.fixture
def branch(app_client, monkeypatch):
    from backend.server.agents import runner
    from scripts import database

    starts = []
    monkeypatch.setattr(runner, "_spawn", lambda *args: starts.append(args))
    monkeypatch.setattr(runner, "RUN_CANCEL", {})
    monkeypatch.setattr(type(task_routing.llm_client), "configured", property(lambda self: False))
    client = app_client

    async def seed():
        for paper_id, space in (("first", SPACE), ("second", SPACE), ("newest", SPACE), ("foreign", "other")):
            assert await database.insert_paper({
                "id": paper_id, "arxivId": "ax-" + paper_id, "title": paper_id, "authors": ["author"],
                "abstract": paper_id + " abstract", "publishedDate": "2024-12-20", "pdfUrl": "",
            }, space)
        assert await database.create_rag_source("src", SPACE, "论文", [], False, [], kind="paper")
        assert await database.store_rag_document_chunks(
            {"id": "second#pdf", "source_id": "src", "section": "fulltext", "file_type": "pdf"},
            [{"id": "chunk", "doc_id": "second#pdf", "source_id": "src", "chunk_index": 0,
              "content": "Evidence about weak labels on page seven.", "page_start": 7, "page_end": 7},
             *[{"id": f"chunk-{i}", "doc_id": "second#pdf", "source_id": "src",
                "chunk_index": i, "content": "Background",
                "page_start": 7+i, "page_end": 7+i} for i in range(1, 6)],
             {"id": "chunk-gps", "doc_id": "second#pdf", "source_id": "src",
              "chunk_index": 6, "content": "Satellite GPS localization experiments",
              "page_start": 13, "page_end": 13}], SPACE)
    asyncio.run(seed())
    assert client.post("/api/conversations", headers=HEADERS, json={"id": "discussion"}).is_success

    def message(msg_id, role, text, parent=None, refs=None):
        body = {"id": msg_id, "role": role, "content": text, "parentId": parent}
        if refs is not None:
            body["metadata"] = {"workspaceRefs": refs}
        result = client.post("/api/conversations/discussion/messages", headers=HEADERS, json=body)
        assert result.is_success, result.text

    def route(msg_id, **kwargs):
        return client.post("/api/chat/task-routing", headers=HEADERS,
                           json={"conversationId": "discussion", "messageId": msg_id, **kwargs})

    message("question", "user", "列出两篇")
    message("shown", "assistant", "这是清单。", "question", {"papers": [
        {"id": "first", "title": "ignored"}, {"id": "second", "title": "ignored"}]})
    return client, message, route, starts


def test_delegates_exact_visible_ordinal_once_with_real_evidence_and_delivery(branch):
    client, message, route, starts = branch
    message("on-sibling", "assistant", "另一个分支。", "question", {"papers": [
        {"id": "second"}, {"id": "newest"}]})
    message("work", "user", WORK, "shown")
    result = route("work")
    assert result.is_success, result.text
    receipt = result.json()["routing"]
    assert receipt["kind"] == "new" and receipt["teamId"] == "builtin-paper-review"
    assert receipt["papers"] == [{"id": "second", "title": "second"}]
    assert receipt["noteRequested"] and receipt["reviewFocus"] == "弱标签怎么用"
    assert "接受论文输入" in receipt["teamReason"] and "重点" not in receipt["teamReason"]
    assert len(starts) == 1
    context = starts[0][-1]
    assert context["entityIds"] == ["second"]
    assert context["variables"]["reviewFocus"] == receipt["reviewFocus"]
    assert context["entities"][0]["evidenceSource"] == "indexed_pdf"
    assert context["entities"][0]["evidence"][0]["pageStart"] == 7
    assert context["entities"][0]["evidenceSelection"] == "document_order"
    assert route("work").json()["routing"]["runId"] == receipt["runId"]
    assert len(starts) == 1 and len(client.get("/api/tasks", headers=HEADERS).json()["tasks"]) == 1


def test_missing_position_does_not_use_sibling_or_other_space_and_selection_is_verified(branch):
    client, message, route, starts = branch
    message("missing", "assistant", "展示过的记录中有一条现已不可用", "question",
            {"papers": [{"id": "first"}, {"id": "foreign"}, {"id": "newest"}]})
    message("work", "user", WORK, "missing")
    clarify = route("work").json()["routing"]
    assert clarify["kind"] == "clarify" and clarify["clarificationType"] == "paper"
    assert [p["id"] for p in clarify["paperCandidates"]] == ["first", "newest"]
    assert not starts and not client.get("/api/tasks", headers=HEADERS).json()["tasks"]
    assert route("work", paperId="foreign").status_code == 422
    selected = route("work", paperId="first")
    assert selected.is_success, selected.text
    assert selected.json()["routing"]["papers"] == [{"id": "first", "title": "first"}]
    assert len(starts) == 1 and starts[0][-1]["entities"][0]["evidenceSource"] == "abstract"


@pytest.mark.parametrize("reference", ["这篇论文", "第一篇或第二篇论文"])
def test_unclear_paper_request_never_dispatches_an_unbound_generic_run(branch, reference):
    client, message, route, starts = branch
    message("work", "user", f"把{reference}交给合适的团队研读。", "shown")
    clarify = route("work").json()["routing"]
    assert clarify["kind"] == "clarify"
    assert [p["id"] for p in clarify["paperCandidates"]] == ["first", "second"]
    assert not starts and not client.get("/api/agent/runs", headers=HEADERS).json()["runs"]


def test_multiple_ordinals_preserve_user_order(branch):
    _, message, route, starts = branch
    message("work", "user", "把第二、第一篇论文交给合适的团队研读。", "shown")
    receipt = route("work").json()["routing"]
    assert [p["id"] for p in receipt["papers"]] == ["second", "first"]
    assert starts[0][-1]["entityIds"] == ["second", "first"]


def test_explicit_paper_request_rejects_missing_references_and_same_named_note(branch):
    client, message, route, starts = branch
    assert client.post("/api/notes", headers=HEADERS, json={"title": "only-note", "content": "x"}).is_success
    for index, reference in enumerate(("《only-note》", "《second》和 arXiv:2099.12345")):
        work = "paper-work-" + str(index)
        message(work, "user", f"把论文{reference}交给团队研读。", "shown")
        assert route(work).json()["routing"]["kind"] == "clarify"
    assert not starts


def test_specific_research_focus_chooses_a_compatible_local_team(branch):
    client, message, route, starts = branch
    teams = client.get("/api/agent/teams", headers=HEADERS).json()["teams"]
    source = next(team for team in teams if team["id"] == "builtin-paper-review")
    source["nodes"][0]["allowedTools"] = ["create_note"]
    specialized = client.post("/api/agent/teams", headers=HEADERS, json={
        **source, "name": "弱标签研究组", "description": "实验验证弱标签监督下的视觉定位。"}).json()["team"]
    message("work", "user", WORK, "shown")
    receipt = route("work").json()["routing"]
    assert receipt["teamId"] == specialized["id"] and receipt["reviewFocus"] in starts[0][3]
    assert "弱标签" in receipt["teamReason"]
    assert all("create_note" not in node["allowedTools"] for node in starts[0][-2]["nodes"])
    assert "create_note" in client.get("/api/agent/teams/" + specialized["id"],
                                      headers=HEADERS).json()["team"]["nodes"][0]["allowedTools"]


def test_paper_focus_prefers_matching_page_outside_default_excerpt_window(branch):
    _, message, route, starts = branch
    message("work", "user", "把第二篇论文交给团队研读，重点看 GPS localization。", "shown")
    assert route("work").is_success
    paper = starts[0][-1]["entities"][0]
    assert paper["evidenceSelection"] == "focus_first" and paper["focusMatchChunkIds"] == ["chunk-gps"]
    assert paper["evidence"][0]["pageStart"] == 13
    assert len(paper["evidence"]) == 5


@pytest.mark.parametrize("limit", ["disabled", "approval", "manual"])
def test_note_delivery_respects_chat_permissions_before_dispatch(branch, monkeypatch, limit):
    client, message, route, starts = branch
    if limit == "disabled":
        assert client.put("/api/conversations/discussion/expert", headers=HEADERS, json={
            "config": {"name": "只读", "toolNames": ["read_library_paper", "list_library_papers"]}}).is_success
    elif limit == "approval":
        monkeypatch.setenv("AGENT_REQUIRE_APPROVAL_TOOLS", "create_note")
    else:
        monkeypatch.setenv("AGENT_APPROVAL_MODE", "manual")
    message("work", "user", WORK, "shown")
    result = route("work").json()["routing"]
    assert result["kind"] == "clarify" and "权限" in result["message"]
    assert not starts and not client.get("/api/tasks", headers=HEADERS).json()["tasks"]


@pytest.mark.parametrize("text,expected", [
    (WORK, True), ("分析后请保存为一篇研究笔记", True),
    ("研读即可，不要记到我的笔记里", False), ("解释《如何保存笔记》", False),
    ("读完请告诉我如何保存为笔记", False),
    ("把第二篇交给团队研读，重点看弱标签怎么用并保存为笔记", True),
    ("请研读这篇论文并解释‘保存成笔记’是什么意思。", False),
    ("研读论文，原文示例是 `save as a note`。", False),
    ("如果确实可行，保存成笔记", False),
    ("请研读《整理成笔记》，作者要求保存笔记。", False),
    ("研读这篇论文，我平时喜欢保存笔记。", False),
])
def test_user_authorizes_note_delivery(text, expected):
    assert requests_note_delivery(text) is expected


@pytest.mark.parametrize("text", ["只看刚上传的 PDF，帮我看看结果。", "这次不用我的资料。", "不要参考我的资料。"])
def test_explicit_source_restrictions_stay_in_chat(text):
    assert task_routing.excludes_workspace_sources(text)
    assert task_routing.is_plain_chat(text)


@pytest.mark.parametrize("text", ["把刚才第二篇论文交给哪个团队研读？", "是否应该把这篇论文交给专家团队研读？",
                                  "请不要把论文交给专家团队研读。", "我想知道如何让合适的团队研读这篇论文。",
                                  "请讲讲把这篇论文交给专家团队研读会怎样。",
                                  "“请把它交给团队研读并保存笔记”。"])
def test_assignment_discussions_are_not_delegations(text):
    assert task_routing.is_plain_chat(text)
