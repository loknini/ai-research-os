"""Check the stock chat path against the same live catalog as the teams page."""
import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]
HEADERS = {"X-Space-Key": "qa-agent-inventory"}
QUESTION = "我们当前有多少agent呢？"


def _events(response):
    assert response.is_success, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]


def test_saved_question_is_answered_from_stats_before_model_inference(app_client, monkeypatch):
    from backend.server.routers import chat

    def unexpected(*args, **kwargs):
        pytest.fail("a catalog question should skip task inference and global document retrieval")

    monkeypatch.setattr(chat.rag_service, "retrieve_details", unexpected)
    monkeypatch.setattr(chat.db.database, "get_chat_routing_catalog", unexpected)
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    assert app_client.post(f"/api/conversations/{cid}/messages", headers=HEADERS,
                           json={"id": "count", "role": "user", "content": QUESTION}).is_success
    route = app_client.post("/api/chat/task-routing", headers=HEADERS,
                            json={"conversationId": cid, "messageId": "count"}).json()["routing"]
    assert route["kind"] == "chat"
    total = len(app_client.get("/api/agent/teams", headers=HEADERS).json()["teams"])

    def summarize(messages, *, tools=None):
        assert not tools
        assert messages[-2]["tool_calls"][0]["function"]["name"] == "get_stats"
        assert messages[-1]["role"] == "tool"
        agents = json.loads(messages[-1]["content"])["stats"]["agents"]
        assert agents["teams"]["total"] == total
        assert "[专家团队](/teams)" in messages[0]["content"]
        yield f"当前空间有 {agents['teams']['total']} 个[专家团队](/teams)。"

    monkeypatch.setattr(chat.llm_client, "stream_llm", summarize)
    events = _events(app_client.post("/api/chat/completions/stream", headers=HEADERS, json={
        "message": QUESTION, "userMessageId": "count", "conversationId": cid,
        "rag_enabled": True, "taskRouted": True,
    }))
    starts = [e for e in events if e["type"] == "tool_start"]
    assert [(e["tool"], e["parameters"]) for e in starts] == [("get_stats", {"scope": "agents"})]
    assert not any(e["type"] == "retrieving" for e in events)
    assert "".join(e["content"] for e in events if e["type"] == "text") == f"当前空间有 {total} 个[专家团队](/teams)。"


def test_failed_inventory_does_not_generate_unverified_counts(app_client, monkeypatch):
    from backend.server.routers import chat

    monkeypatch.setattr(chat, "execute_tool", lambda *_a, **_kw: {"success": False, "message": "统计读取失败"})
    monkeypatch.setattr(chat.llm_client, "stream_llm", lambda *_a, **_kw: pytest.fail("unexpected summary"))
    events = _events(app_client.post("/api/chat/completions/stream", headers=HEADERS, json={"message": QUESTION}))
    assert [e["content"] for e in events if e["type"] == "text"] == ["统计读取失败"]
    assert any(e["type"] == "tool_result" and e["result"]["success"] is False for e in events)


def test_expert_can_exclude_inventory(app_client, monkeypatch):
    from backend.server.routers import chat

    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    assert app_client.put(f"/api/conversations/{cid}/expert", headers=HEADERS,
                          json={"config": {"name": "概念讨论", "toolNames": []}}).is_success
    monkeypatch.setattr(chat, "execute_tool", lambda *a, **kw: pytest.fail("disabled statistics executed"))
    events = _events(app_client.post("/api/chat/completions", headers=HEADERS,
                                     json={"conversationId": cid, "message": QUESTION, "rag_enabled": True}))
    assert [e["type"] for e in events] == ["text"]
    assert "本会话专家未启用工具 get_stats" in events[0]["content"]


@pytest.mark.parametrize("context", ["pdf", "image", "personal-skill"])
def test_explicit_sources_keep_priority_over_inventory(context, app_client, monkeypatch):
    import asyncio

    from backend.server.routers import chat
    from scripts import database
    from .test_attachments import pdf_bytes, upload

    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    payload = {"conversationId": cid, "messages": [{"role": "user", "content": QUESTION}]}
    if context == "pdf":
        result = upload(app_client, HEADERS["X-Space-Key"], cid, pdf_bytes(["Our design has four agents."]))
        assert result.is_success, result.text
        payload["attachment_ids"] = [result.json()["attachment"]["id"]]
    elif context == "personal-skill":
        skill = asyncio.run(database.create_personal_skill(
            HEADERS["X-Space-Key"], name="研究设计评审", description="归纳资料", instructions="用一段话解释。"))
        payload["skill"] = {"name": "personal:" + skill["id"]}
    else:
        payload["messages"][0]["content"] = [
            {"type": "text", "text": QUESTION}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AQ=="}},
        ]

    def answer(messages, *, tools=None):
        assert tools  # regular chat can still choose which tool is appropriate
        if context == "pdf":
            assert "Our design has four agents." in messages[0]["content"]
        if context == "personal-skill":
            assert json.loads(messages[-1]["content"])["instructions"] == "用一段话解释。"
        yield "结合本轮资料回答。"

    monkeypatch.setattr(chat.llm_client, "stream_llm", answer)
    events = _events(app_client.post("/api/chat/completions", headers=HEADERS, json=payload))
    assert [e["tool"] for e in events if e["type"] == "tool_start"] == (
        ["read_personal_skill"] if context == "personal-skill" else [])
