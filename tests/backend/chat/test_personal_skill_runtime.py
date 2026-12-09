"""Personal skill selectors and ordinary model calls share the workspace read tool."""
import asyncio
import json

import pytest

from backend.server.routers import chat
from backend.server.services.chat_tools import execute_chat_tool
from scripts import database


pytestmark = [pytest.mark.fast, pytest.mark.core]
SPACE = "personal-runtime"
HEADERS = {"X-Space-Key": SPACE}
LIST = "list_personal_skills"
READ = "read_personal_skill"


@pytest.fixture
def skills(app_client):
    def create(space, name, body, enabled=True):
        return asyncio.run(database.create_personal_skill(
            space, name=name, description="论文证据评审", instructions=body, enabled=enabled))

    return (create(SPACE, "我的评审", "用证据与局限两栏比较。"),
            create(SPACE, "旧评审", "停用的旧流程。", enabled=False),
            create("other", "我的评审", "另一个空间的流程。"))


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]


@pytest.mark.parametrize("invocation", ["automatic", "selection", "slash"])
def test_model_receives_personal_instructions_only_as_tool_result(app_client, monkeypatch, skills, invocation):
    skill, _, other = skills
    selector = "personal:" + skill["id"]
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    expert = app_client.put(f"/api/conversations/{cid}/expert", headers=HEADERS,
                            json={"config": {"toolNames": [LIST, READ]}})
    assert expert.is_success, expert.text
    menu = app_client.get(f"/api/chat/commands?conversationId={cid}", headers=HEADERS).json()["commands"]
    command, = menu
    assert (command["name"], command["toolName"], command["title"]) == (selector, READ, skill["name"])
    assert skill["instructions"] not in str(menu)

    def stream(messages, *, tools):
        assert {item["function"]["name"] for item in tools} == {LIST, READ}
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        assert not any(skill["instructions"] in str(m["content"]) for m in messages if m["role"] != "tool")
        if not results:
            assert invocation == "automatic"
            yield {"tool_calls": [{"id": "list", "name": LIST, "arguments": {"query": "证据"}}]}
        elif "skills" in results[-1]:
            row, = results[-1]["skills"]
            assert row == {key: skill[key] for key in ("id", "name", "description", "version")}
            yield {"tool_calls": [{"id": "read", "name": READ, "arguments": {"id": row["id"]}}]}
        else:
            assert results[-1]["instructions"] == skill["instructions"]
            assert results[-1]["version"] == 1
            yield "按证据和局限比较。"

    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    payload = {"conversationId": cid, "message": "使用我的论文评审方法。"}
    if invocation == "selection":
        payload["skill"] = {"name": selector}
    elif invocation == "slash":
        # JSON in the user's task can never replace the selected record or its space.
        payload["message"] = command["command"] + ' ' + json.dumps({"id": other["id"], "space_id": "other"})
    trace = events(app_client.post("/api/chat/completions", headers=HEADERS, json=payload))
    assert [e["tool"] for e in trace if e["type"] == "tool_start"] == (
        [LIST, READ] if invocation == "automatic" else [READ])
    assert "按证据和局限比较。" in [e.get("content") for e in trace]


def test_personal_skill_uses_selected_knowledge_sources_without_selector_in_query(app_client, monkeypatch, skills):
    skill, _, _ = skills
    question = "具体怎样评估样本偏差？"

    async def retrieve(space, query, *, top_k, source_ids):
        assert (space, query, source_ids) == (SPACE, question, ["chosen-source"])
        return {"hits": [], "mode": "empty", "elapsedMs": 0}

    def stream(messages, **kwargs):
        assert json.loads(messages[-1]["content"])["instructions"] == skill["instructions"]
        yield "已参考所选评审方法。"

    monkeypatch.setattr(chat.rag_service, "retrieve_details", retrieve)
    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    trace = events(app_client.post("/api/chat/completions", headers=HEADERS, json={
        "message": f"/skill personal:{skill['id']} {question}", "rag_enabled": True, "rag_source_ids": ["chosen-source"],
    }))
    retrieval, = [e["retrieval"] for e in trace if e["type"] == "rag_retrieval"]
    assert retrieval["mode"] == "empty" and retrieval["queryStrategy"] == "original"
    assert retrieval["searchQuery"] == question


def test_reader_checks_live_version_space_and_expert_scope(app_client, monkeypatch, skills):
    skill, disabled, other = skills
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    endpoint = f"/api/conversations/{cid}/expert"
    assert app_client.put(endpoint, headers=HEADERS, json={"config": {"toolNames": [LIST]}}).is_success
    assert app_client.get(f"/api/chat/commands?conversationId={cid}", headers=HEADERS).json()["commands"] == []
    monkeypatch.setattr(chat.llm_client, "stream_llm", lambda *a, **kw: pytest.fail("blocked skill sent to LLM"))
    payload = {"message": "评审", "skill": {"name": "personal:" + skill["id"]}, "conversationId": cid}
    blocked = events(app_client.post("/api/chat/completions", headers=HEADERS, json=payload))
    assert [e["type"] for e in blocked] == ["text"]
    assert "本会话专家未启用" in blocked[0]["content"]
    assert execute_chat_tool(READ, {"id": skill["id"], "space_id": "other"}, SPACE)["error"] == "INVALID_TOOL_ARGUMENTS"
    for unavailable in (disabled, other):
        assert execute_chat_tool(READ, {"id": unavailable["id"]}, SPACE)["error"] == "NOT_FOUND"

    def replace(version, enabled):
        return asyncio.run(database.update_personal_skill(SPACE, skill["id"], expected_version=version,
                           name="评审改名", description="用途", instructions="新版流程。", enabled=enabled))

    replace(1, True)
    assert execute_chat_tool(READ, {"id": skill["id"]}, SPACE)["instructions"] == "新版流程。"
    replace(2, False)
    assert app_client.put(endpoint, headers=HEADERS, json={"config": {"toolNames": [READ]}}).is_success
    stale = events(app_client.post("/api/chat/completions", headers=HEADERS, json=payload))
    result, = [e["result"] for e in stale if e["type"] == "tool_result"]
    assert result["error"] == "NOT_FOUND" and "instructions" not in result


def test_agent_node_reads_current_space_with_its_configured_tools(app_client, monkeypatch, skills):
    from backend.server.agents import service, teams

    skill, _, other = skills
    assert {tool["name"] for tool in teams.list_tool_capabilities() if tool["policy"] == "safe"} >= {LIST, READ}

    def stream(messages, *, tools, **kwargs):
        assert [t["function"]["name"] for t in tools] == [READ]
        if not any(m["role"] == "tool" for m in messages):
            yield {"tool_calls": [
                {"id": "own", "name": READ, "arguments": {"id": skill["id"]}},
                {"id": "other", "name": READ, "arguments": {"id": other["id"]}},
                {"id": "scope", "name": LIST, "arguments": {}},
            ]}
        else:
            replies = {m["tool_call_id"]: json.loads(m["content"]) for m in messages if m["role"] == "tool"}
            assert replies["own"]["instructions"] == skill["instructions"]
            assert replies["other"]["error"] == "NOT_FOUND" and replies["scope"]["blocked"]
            yield "按方法完成评审。"

    monkeypatch.setattr(service.llm_client, "stream_llm", stream)
    trace = list(service.run_role("review", "评审这段材料", SPACE, node_spec={
        "name": "评审员", "systemPrompt": "使用已有方法。", "allowedTools": [READ]}))
    assert any(e["type"] == "complete" for e in trace)
