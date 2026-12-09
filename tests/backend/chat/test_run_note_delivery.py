"""The dispatch receipt, report delivery and later progress query share a durable branch."""
import asyncio
import json
import time

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]
SPACE = "report-space"
HEADERS = {"X-Space-Key": SPACE}
TEAM = {"id": "review", "name": "研读团队", "outputNodeId": "editor", "nodes": [{"id": "editor", "name": "编辑"}]}
SUMMARY = {"editor": {"structured": {"title": "弱标签", "markdown": "正文与依据（第 2 页）", "tags": ["研读"]}}}


def _create_conversation(client):
    assert client.post("/api/conversations", headers=HEADERS, json={"id": "discussion"}).is_success
    _message(client, "source")


def _message(client, message_id, parent_id=None, text=None):
    assert client.post("/api/conversations/discussion/messages", headers=HEADERS, json={
        "id": message_id, "parentId": parent_id, "role": "user", "content": text or message_id,
    }).is_success


async def _submit(db, *, note_requested):
    assert await db.insert_paper({"id": "p", "arxivId": "paper", "title": "论文", "abstract": "作者摘要",
                                  "authors": [], "publishedDate": "2026-01-01", "pdfUrl": ""}, SPACE)
    return (await db.record_chat_task_route(SPACE, "discussion", "source", {
        "kind": "new", "taskTitle": "研读", "noteRequested": note_requested,
    }, requirement="研读", team_snapshot=TEAM, input_context={"kind": "papers", "entityIds": ["p"]}))["runId"]


def _finish(db, run_id):
    assert asyncio.run(db.finish_agent_run(run_id, SPACE, "completed", {"type": "run_complete"},
                                          result_summary=SUMMARY))


def test_closed_chat_delivers_once_and_preserves_deleted_note_receipt(app_client):
    from scripts import database as db

    _create_conversation(app_client)
    run_id = asyncio.run(_submit(db, note_requested=True))
    path = f"/api/agent/runs/{run_id}"
    assert app_client.post(path + "/note", headers=HEADERS).status_code == 409
    _finish(db, run_id)
    # The API lifespan drains the durable request without any chat subscription.
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        delivery = app_client.get(path + "/status", headers=HEADERS).json()["run"]["delivery"]
        if delivery["status"] == "saved":
            break
        time.sleep(0.05)
    assert delivery["status"] == "saved" and delivery["noteAvailable"]
    assert app_client.post(path + "/note", headers=HEADERS).json()["delivery"] == delivery
    assert app_client.get(path, headers=HEADERS).json()["delivery"] == delivery
    notes = asyncio.run(db.get_all_notes(SPACE))
    assert len(notes) == 1 and notes[0]["id"] == delivery["noteId"] and notes[0]["paperId"] == "p"
    assert notes[0]["content"] == SUMMARY["editor"]["structured"]["markdown"]
    assert notes[0]["tags"] == ["Agent运行", "研读"] and notes[0]["aiGenerated"]
    assert app_client.post(path + "/note", headers={"X-Space-Key": "other-space"}).status_code == 404
    assert app_client.get(path + "/status", headers={"X-Space-Key": "other-space"}).status_code == 404
    assert asyncio.run(db.delete_note(notes[0]["id"], SPACE))
    tombstone = app_client.post(path + "/note", headers=HEADERS).json()["delivery"]
    assert tombstone == {**delivery, "noteAvailable": False}
    assert not asyncio.run(db.get_all_notes(SPACE))


def test_manual_legacy_output_can_retry_delivery_without_rerunning(app_client, monkeypatch):
    from scripts import database as db
    from scripts.db.repos import run_deliveries

    _create_conversation(app_client)
    run_id = asyncio.run(_submit(db, note_requested=False))
    _finish(db, run_id)
    path = f"/api/agent/runs/{run_id}"
    assert app_client.get(path + "/status", headers=HEADERS).json()["run"]["delivery"] is None
    real_insert = run_deliveries.insert_note

    async def late_failure(*args, **kwargs):
        assert await real_insert(*args, **kwargs)
        raise ValueError("注入写入故障")

    monkeypatch.setattr(run_deliveries, "insert_note", late_failure)
    assert app_client.post(path + "/note", headers=HEADERS).status_code == 409
    assert not asyncio.run(db.get_all_notes(SPACE))
    run = app_client.get(path + "/status", headers=HEADERS).json()["run"]
    assert run["status"] == "completed" and run["delivery"]["status"] == "failed"
    assert run["delivery"]["error"] == "注入写入故障"
    monkeypatch.setattr(run_deliveries, "insert_note", real_insert)

    async def retry():
        results = await asyncio.gather(*(db.save_run_note(SPACE, run_id, manual=True) for _ in range(5)))
        assert len({item["noteId"] for item in results}) == 1
        assert len(await db.get_all_notes(SPACE)) == 1
        assert len(await db.get_agent_run_events(run_id, SPACE)) == 1
    asyncio.run(retry())


def test_restart_recovers_a_completed_undelivered_report(isolated_runtime):
    from fastapi.testclient import TestClient
    from scripts import database as db
    from backend.server.main import app

    previous = db.DATA_DIR, db.DB_PATH
    db.configure_paths(data_dir=isolated_runtime.data_dir)
    try:
        with TestClient(app) as first:
            _create_conversation(first)
            run_id = asyncio.run(_submit(db, note_requested=True))
        # Simulate termination immediately after the run commits its primary output.
        _finish(db, run_id)
        assert asyncio.run(db.get_run_note_delivery(SPACE, run_id))["status"] == "pending"
        with TestClient(app) as resumed:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                progress = resumed.get(f"/api/agent/runs/{run_id}/status", headers=HEADERS).json()["run"]
                if progress["delivery"]["noteAvailable"]:
                    break
                time.sleep(0.05)
            assert progress["delivery"]["status"] == "saved"
            assert len(asyncio.run(db.get_all_notes(SPACE))) == 1
            assert len(asyncio.run(db.get_agent_run_events(run_id, SPACE))) == 1
    finally:
        db.configure_paths(data_dir=previous[0], db_path=previous[1])


def test_progress_without_branch_dispatch_reports_missing_run(app_client, monkeypatch):
    from backend.server.routers import chat

    _create_conversation(app_client)
    _message(app_client, "no-run", "source", "卡在哪了？")
    monkeypatch.setattr(chat.llm_client, "stream_llm", lambda *args, **kwargs: pytest.fail("unverified run status"))
    response = app_client.post("/api/chat/completions/stream", headers=HEADERS, json={
        "conversationId": "discussion", "userMessageId": "no-run", "message": "卡在哪了？",
        "rag_enabled": True, "rag_auto": True,
    })
    assert response.is_success and "当前会话分支找不到这项委托" in response.text
    assert "retrieving" not in response.text


def test_progress_tool_uses_only_ancestors_and_real_receipts(app_client, monkeypatch):
    from scripts import database as db
    from backend.server.routers import chat
    from backend.server.services.skill_tool_context import make_skill_turn, execute_in_skill_turn
    from backend.server.services.chat_tools import get_chat_tools, execute_chat_tool

    _create_conversation(app_client)
    run_id = asyncio.run(_submit(db, note_requested=False))
    _message(app_client, "branch", "source", "做完了吗？")
    assert asyncio.run(db.create_agent_tool_approval("review", run_id, SPACE, "create_task",
                                                   {"private": "不交给模型"}, node_id="editor"))
    waiting = app_client.get(f"/api/agent/runs/{run_id}/status", headers=HEADERS).json()["run"]
    assert waiting["waitingApprovalCount"] == 1
    assert waiting["waitingFor"] == [{"nodeId": "editor", "tool": "create_task"}]
    assert asyncio.run(db.decide_agent_tool_approval("review", run_id, SPACE, approved=True))
    _finish(db, run_id)
    question = {"role": "user", "content": "做完了吗？"}

    def model(messages, **kwargs):
        result = json.loads(messages[-1]["content"])
        assert result["run"]["id"] == run_id and result["run"]["status"] == "completed"
        assert "resultSummary" not in result["run"]
        yield "研读已完成"

    monkeypatch.setattr(chat.llm_client, "stream_llm", model)
    response = app_client.post("/api/chat/completions/stream", headers=HEADERS, json={
        "conversationId": "discussion", "userMessageId": "branch", "messages": [question], "rag_enabled": True,
    })
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
    assert [event["tool"] for event in events if event["type"] == "tool_start"] == ["read_run_status"]
    assert "研读已完成" in "".join(event["content"] for event in events if event["type"] == "text")
    assert not execute_chat_tool("read_run_status", {}, space_id=SPACE)["success"]
    _message(app_client, "sibling", "source")
    sibling_id = asyncio.run(db.record_chat_task_route(SPACE, "discussion", "sibling", {
        "kind": "new", "taskTitle": "另一分支",
    }, requirement="另一分支", team_snapshot=TEAM))["runId"]
    turn, _ = make_skill_turn(SPACE, "进度", get_chat_tools(), chat_anchor=("discussion", "branch"))
    def read(params):
        return execute_in_skill_turn(turn, execute_chat_tool, "read_run_status", params, space_id=SPACE)
    assert read({"runId": sibling_id})["error"] == "NOT_FOUND"
    assert read({"runId": run_id, "spaceId": "malicious"})["error"] == "INVALID_TOOL_ARGUMENTS"
    assert asyncio.run(db.branch_run_id("other-space", "discussion", "branch", run_id)) is None


@pytest.mark.parametrize("terminal", ["cancelled", "failed"])
def test_failed_or_cancelled_research_never_delivers_a_note(terminal, app_client):
    from scripts import database as db

    _create_conversation(app_client)
    run_id = asyncio.run(_submit(db, note_requested=True))
    if terminal == "cancelled":
        assert asyncio.run(db.cancel_agent_run(run_id, SPACE))
    else:
        assert asyncio.run(db.finish_agent_run(run_id, SPACE, "failed", {"type": "run_failed"}))
    assert not asyncio.run(db.finish_agent_run(run_id, SPACE, "completed", {"type": "run_complete"},
                                              result_summary=SUMMARY))
    assert asyncio.run(db.get_run_note_delivery(SPACE, run_id)) is None
    assert not asyncio.run(db.list_ready_run_notes()) and not asyncio.run(db.get_all_notes(SPACE))


def test_chat_delegation_runs_team_and_delivers_its_actual_primary_output(app_client, monkeypatch):
    from backend.server.agents import service
    from backend.server.services import task_routing
    from scripts import database as db

    monkeypatch.setattr(type(task_routing.llm_client), "configured", property(lambda self: False))
    report = SUMMARY["editor"]["structured"]
    prompts = []

    def model(messages, **kwargs):
        prompts.append(messages[-1]["content"])
        if "综述编辑" in messages[0]["content"]:
            return json.dumps(report, ensure_ascii=False)
        return "根据输入摘要分析弱标签。"

    monkeypatch.setattr(service.llm_client, "stream_llm", lambda messages, **opts: iter([model(messages, **opts)]))
    monkeypatch.setattr(service, "call_llm", model)
    _create_conversation(app_client)
    assert asyncio.run(db.insert_paper({"id": "paper-a", "arxivId": "a", "title": "弱标签研究",
                                       "abstract": "作者摘要：从定位标签学习。", "authors": [],
                                       "publishedDate": "2026-01-01", "pdfUrl": ""}, SPACE))
    _message(app_client, "delegate", "source", "请把《弱标签研究》交给团队研读，完成后保存为笔记。")
    route_body = {"conversationId": "discussion", "messageId": "delegate"}
    routed = app_client.post("/api/chat/task-routing", headers=HEADERS, json=route_body)
    assert routed.is_success, routed.text
    receipt = routed.json()["routing"]
    assert receipt["papers"] == [{"id": "paper-a", "title": "弱标签研究"}] and receipt["noteRequested"]
    run_id = receipt["runId"]
    path = f"/api/agent/runs/{run_id}"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        run = app_client.get(path + "/status", headers=HEADERS).json()["run"]
        if run["status"] == "failed" or run["delivery"]["noteAvailable"]:
            break
        time.sleep(0.05)
    assert run["status"] == "completed", run
    assert len(prompts) == len(run["nodes"]) == 4 and all("弱标签研究" in prompt for prompt in prompts)
    assert all(node["status"] == "completed" for node in run["nodes"])
    assert run["delivery"]["status"] == "saved"
    assert app_client.get(path, headers=HEADERS).json()["primaryOutput"] == report
    assert app_client.post(path + "/note", headers=HEADERS).json()["delivery"] == run["delivery"]
    assert app_client.post("/api/chat/task-routing", headers=HEADERS, json=route_body).json()["routing"] == receipt
    notes = asyncio.run(db.get_all_notes(SPACE))
    assert len(notes) == 1 and notes[0]["content"] == report["markdown"] and notes[0]["paperId"] == "paper-a"
