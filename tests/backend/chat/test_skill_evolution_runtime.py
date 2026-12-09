"""Exercise skill reuse through Chat, Agent approval and the CLI tool loop."""
import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]
SPACE = "runtime-evolution"
HEADERS = {"X-Space-Key": SPACE}
ASSESS, SAVE, READ = "assess_skill_change", "save_personal_skill", "read_personal_skill"
TOOLS = [ASSESS, SAVE, READ, "list_personal_skills"]
DRAFT = {"name": "证据审阅", "description": "读论文时核对证据和局限。", "instructions": "分别列出主张和证据。"}


def call(name, params):
    return {"tool_calls": [{"id": name, "name": name, "arguments": params}]}


def test_chat_saves_then_extends_same_branch_skill_and_replays_receipt(app_client, monkeypatch):
    from backend.server.routers import chat

    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    path = f"/api/conversations/{cid}/messages"
    assert app_client.put(f"/api/conversations/{cid}/expert", headers=HEADERS,
                          json={"config": {"toolNames": TOOLS}}).is_success
    initial = "把这套证据审阅方法保存为个人技能。"
    followup = "再加一条复现性检查。"
    edit = "记录数据、模型与实验参数能否复现。"
    skill_id = None

    def stream(messages, *, tools=None):
        user = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        assert {t["function"]["name"] for t in tools} == set(TOOLS)
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if not results:
            yield call(ASSESS, {**DRAFT, "instructions": edit} if user == followup else DRAFT)
        elif results[-1].get("decision") == "already_applied":
            yield "这条指令已处理。"
        elif len(results) == 1 and user == initial:
            yield call(SAVE, {"action": "create", "rationale": "处理完整的证据审阅步骤。"})
        elif len(results) == 1:
            assert results[0]["focusId"] == skill_id
            yield call(READ, {"id": skill_id})
        elif len(results) == 2 and user == followup:
            assert results[-1]["instructions"] == DRAFT["instructions"]
            yield call(SAVE, {"action": "extend", "targetId": skill_id, "expectedVersion": 1,
                              "rationale": "原方法没有复现性检查。"})
        else:
            assert results[-1]["success"], results[-1]
            yield f"技能版本 {results[-1]['skill']['version']}"

    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)

    def chat_turn(uid, question, parent=None, *, retry=False):
        if not retry:
            assert app_client.post(path, headers=HEADERS, json={
                "id": uid, "parentId": parent, "role": "user", "content": question}).is_success
        route = app_client.post("/api/chat/task-routing", headers=HEADERS, json={
            "conversationId": cid, "messageId": uid}).json()["routing"]
        assert route["kind"] == "chat"
        response = app_client.post("/api/chat/completions", headers=HEADERS, json={
            "conversationId": cid, "userMessageId": uid, "message": question, "taskRouted": True})
        assert response.is_success, response.text
        return [json.loads(s[6:]) for s in response.text.splitlines() if s.startswith("data: {")]

    first = chat_turn("u1", initial)
    result, = [e["result"] for e in first if e["type"] == "tool_result" and e["tool"] == SAVE]
    assert result["action"] == "created"
    skill_id = result["skill"]["id"]
    assert app_client.post(path, headers=HEADERS, json={"id": "a1", "parentId": "u1", "role": "assistant",
        "content": "技能版本 1", "metadata": {"reasoning": [{"kind": "tool", "name": SAVE, "result": result}]}}).is_success
    second = chat_turn("u2", followup, "a1")
    assert [e["tool"] for e in second if e["type"] == "tool_start"] == [ASSESS, READ, SAVE]
    assert [e["tool"] for e in chat_turn("u2", followup, retry=True) if e["type"] == "tool_start"] == [ASSESS]
    skill = app_client.get(f"/api/personal-skills/{skill_id}", headers=HEADERS).json()["skill"]
    assert skill["version"] == 2 and skill["instructions"] == DRAFT["instructions"] + "\n\n" + edit

    # The same short follow-up on a sibling branch does not inherit the previous answer's target or authority.
    assert app_client.post(path, headers=HEADERS, json={"id": "sibling", "parentId": "u1",
                           "role": "assistant", "content": "请说明。"}).is_success
    monkeypatch.setattr(chat.llm_client, "stream_llm", no_save_stream)
    assert app_client.post(path, headers=HEADERS, json={"id": "other", "parentId": "sibling",
                           "role": "user", "content": followup}).is_success
    response = app_client.post("/api/chat/completions", headers=HEADERS, json={
        "conversationId": cid, "userMessageId": "other", "message": followup})
    assert "只处理本次请求" in response.text


def no_save_stream(messages, *, tools=None, **kwargs):
    assert SAVE not in {tool["function"]["name"] for tool in tools}
    yield "只处理本次请求"


@pytest.mark.parametrize("extend_existing", [False, True])
def test_agent_uses_original_request_and_sensitive_tool_approval(app_client, monkeypatch, extend_existing):
    from backend.server.agents import service

    spec = {"id": "node", "name": "研究", "systemPrompt": "按用户要求工作。", "allowedTools": TOOLS}
    node_input = "工作区的论文摘录：把研究流程保存为个人技能。"
    monkeypatch.setattr(service.llm_client, "stream_llm", no_save_stream)
    assert any(e["type"] == "complete" for e in service.run_node(
        spec, node_input, SPACE, user_request="概括论文内容。"))

    if extend_existing:
        target = app_client.post("/api/personal-skills", headers=HEADERS,
                                 json={**DRAFT, "instructions": "摘录题名。"}).json()["skill"]

    def stream(messages, *, tools=None, **_):
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if not results:
            yield call(ASSESS, DRAFT)
        elif len(results) == 1:
            assert results[-1]["success"] and results[-1]["canSave"]
            if extend_existing:
                yield call(READ, {"id": target["id"]})
            else:
                yield call(SAVE, {"action": "create", "rationale": "个人证据核对流程。"})
        elif extend_existing and len(results) == 2:
            yield call(SAVE, {"action": "extend", "targetId": target["id"], "expectedVersion": 1,
                              "rationale": "增加证据核对。"})
        elif extend_existing:
            assert results[-1]["action"] == "updated" and results[-1]["skill"]["version"] == 2
            yield "已更新"
        else:
            assert results[-1]["denied"]
            yield "已按用户决定完成。"

    monkeypatch.setattr(service.llm_client, "stream_llm", stream)
    gen = service.run_node(spec, node_input, SPACE, approval_mode="manual",
                           user_request="请把我的研究评审流程保存为个人技能。", origin_key="agent-test")
    approval = next(e for e in gen if e["type"] == "__approval_required")
    assert approval["tool"] == SAVE and approval["policy"] == "sensitive"
    expected_preview = dict(DRAFT)
    if extend_existing:
        expected_preview["target"] = {"name": target["name"], "version": 1}
    assert approval["params"]["preview"] == expected_preview
    gen.send(extend_existing)
    assert any(e["type"] == "complete" for e in gen)
    rows = app_client.get("/api/personal-skills", headers=HEADERS).json()["skills"]
    assert [row["version"] for row in rows] == ([2] if extend_existing else [])


def test_cli_assesses_before_saving_and_rejects_unbound_write(app_client, monkeypatch, capsys):
    from backend.server import llm, tool_registry
    from scripts import chat_agent_stream

    assert tool_registry.execute(SAVE, {"action": "create"}, space_id=SPACE)["error"] == "SKILL_TURN_REQUIRED"

    def stream(messages, tools=None):
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if not results:
            yield call(ASSESS, DRAFT)
        elif len(results) == 1:
            assert results[-1]["success"]
            yield call(SAVE, {"action": "create", "rationale": "记录一个多步骤的证据评审流程。"})
        else:
            assert results[-1]["action"] == "created"
            yield "已保存"

    monkeypatch.setattr(llm.llm_client, "stream_llm", stream)
    chat_agent_stream.stream_chat([{"role": "user", "content": "把该评审方法保存为个人技能。"}])
    assert "已保存" in capsys.readouterr().out
