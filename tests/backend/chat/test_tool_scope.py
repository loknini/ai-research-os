"""Chat 与 Agent 能力边界：不可只靠提示词或工具 schema 限制执行。"""
from __future__ import annotations

import importlib
import io
import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


def _events(body: str) -> list[dict]:
    return [json.loads(line[6:]) for line in body.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


def test_tool_arguments_require_an_object():
    from backend.server.tool_calls import parse_tool_arguments

    assert parse_tool_arguments({}) == {}
    assert parse_tool_arguments('{"count": 0}') == {"count": 0}
    for raw in (None, [], 0, False, "", "   ", "{", "[]", "null", "0", '"{}"'):
        assert parse_tool_arguments(raw) is None


@pytest.mark.parametrize("entry", ["chat", "agent", "cli"])
def test_invalid_tool_arguments_skip_execution_and_pair_results(entry, app_client, monkeypatch):
    from backend.server import llm, tool_registry
    from backend.server.agents import service as agent
    from scripts import chat_agent_stream

    requests = []
    executed = []

    def stats(params, space_id=None):
        executed.append(params)
        return {"success": True}

    def unexpected_write(*args, **kwargs):
        pytest.fail("invalid arguments reached the write tool")

    def respond(request, timeout=None):
        requests.append(json.loads(request.data))
        if len(requests) == 1:
            calls = [
                {"index": i, "id": call_id, "function": {"name": name, "arguments": raw}}
                for i, (call_id, name, raw) in enumerate([
                    ("nested", "create_note", '"{}"'), ("broken", "create_note", "{"), ("valid", "get_stats", "{}"),
                ])
            ]
            delta = {"tool_calls": calls}
        else:
            delta = {"content": "完成。"}
        packet = json.dumps({"choices": [{"delta": delta}]})
        return io.BytesIO(f"data: {packet}\ndata: [DONE]\n".encode())

    monkeypatch.setattr(llm.llm_client, "_eff", lambda: {"baseUrl": "http://example.test/v1"})
    monkeypatch.setattr(llm.urllib.request, "urlopen", respond)
    monkeypatch.setattr(tool_registry.get_spec("create_note"), "handler", unexpected_write)
    monkeypatch.setattr(tool_registry.get_spec("get_stats"), "handler", stats)
    if entry == "chat":
        response = app_client.post("/api/chat/completions", headers={"X-Space-Key": "qa-scope"},
                                   json={"message": "查询统计"})
        assert response.status_code == 200
        assert [e["tool"] for e in _events(response.text) if e["type"] == "tool_start"] == ["get_stats"]
    elif entry == "agent":
        events = list(agent.run_role("qa", "查询统计", "qa-scope", approval_mode="strict", node_spec={
            "name": "统计", "systemPrompt": "使用工具", "allowedTools": ["create_note", "get_stats"],
        }))
        assert not any(e["type"] == "__approval_required" for e in events)
    else:
        chat_agent_stream.stream_chat([{"role": "user", "content": "查询统计"}])

    assert executed == [{}]
    assert len(requests) == 2
    messages = requests[1]["messages"]
    calls = next(m["tool_calls"] for m in messages if m.get("tool_calls"))
    assert [c["function"]["arguments"] for c in calls] == ['"{}"', "{", "{}"]
    results = {m["tool_call_id"]: json.loads(m["content"]) for m in messages if m["role"] == "tool"}
    assert results["nested"]["error"] == results["broken"]["error"] == "INVALID_TOOL_ARGUMENTS"
    assert results["valid"]["success"] is True


def test_chat_catalog_refresh_and_execution_boundary(isolated_runtime, monkeypatch):
    from backend.server import skills_bridge, tool_registry
    from scripts import chat_agent_stream

    tools, _execute = importlib.import_module("backend.server.agents.service")._load_agent_tools()
    agent_names = {tool["function"]["name"] for tool in tools}
    chat_names = {tool["function"]["name"] for tool in chat_agent_stream.get_chat_tools()}
    assert {"run_python", "code_review", "demo_echo"} <= agent_names
    assert {"get_stats", "create_note", "create_task", "create_project", "web_search", "arxiv_reader",
            "list_library_papers", "read_library_paper", "search_library_notes", "read_library_note",
            "list_personal_skills", "read_personal_skill", "assess_skill_change", "save_personal_skill"} <= chat_names
    assert chat_names.isdisjoint({"run_python", "code_review", "demo_echo"})

    monkeypatch.setitem(tool_registry._REGISTRY, "future_tool", tool_registry.ToolSpec(
        name="future_tool", description="新工具", parameters={},
        handler=lambda params, space_id: {"success": True},
    ))
    assert "future_tool" not in {tool["function"]["name"] for tool in chat_agent_stream.get_chat_tools()}

    calls = []
    monkeypatch.setattr(tool_registry, "execute", lambda *args, **kwargs: calls.append(args))
    for name in ("run_python", "code_review", "demo_echo", "future_tool"):
        result = chat_agent_stream.execute_tool(name, {}, space_id="qa-scope")
        assert result["error"] == "CHAT_TOOL_NOT_ALLOWED"
    assert calls == []

    # 启停技能后，两层检查都使用最新清单，不依赖模块加载时的 TOOLS 快照。
    monkeypatch.setattr(skills_bridge, "_REGISTRY", {
        name: spec for name, spec in skills_bridge._REGISTRY.items() if name != "web_search"
    })
    assert "web_search" not in {tool["function"]["name"] for tool in chat_agent_stream.get_chat_tools()}
    assert chat_agent_stream.execute_tool("web_search", {}, "qa-scope")["blocked"] is True
    # 即便允许名称的策略被升级，也不能作为 Chat 工具暴露。
    monkeypatch.setattr(tool_registry.get_spec("create_note"), "policy", tool_registry.POLICY_DANGEROUS)
    assert chat_agent_stream.execute_tool("create_note", {}, "qa-scope")["blocked"] is True
    assert calls == []


def test_chat_rejects_unadvertised_calls_and_pairs_results(app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    requests = []
    executed = []

    def stream(messages, *, tools=None, **kwargs):
        requests.append({"messages": list(messages), "tools": tools})
        if tools is not None:
            yield {"tool_calls": [
                {"id": "exec", "name": "run_python", "arguments": {"code": "import numpy"}},
                {"id": "save", "name": "create_note", "arguments": {"title": "unexpected"}},
            ]}
        else:
            yield "下面是 NumPy 实现；如需执行，请[进入专家团队](/teams)。"

    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    monkeypatch.setattr(chat, "execute_tool", lambda *args, **kwargs: executed.append(args))
    response = app_client.post("/api/chat/completions/stream", headers={"X-Space-Key": "qa-scope"},
                               json={"message": "仅使用 numpy 实现 PCA", "system_prompt": "运行代码"})
    assert response.status_code == 200
    assert executed == []
    assert "run_python" not in {tool["function"]["name"] for tool in requests[0]["tools"]}
    assert "编程请求默认只需提供代码" in requests[0]["messages"][0]["content"]
    assert len(requests) == 2 and requests[1]["tools"] is None
    paired = {message["tool_call_id"]: json.loads(message["content"])
              for message in requests[1]["messages"] if message.get("role") == "tool"}
    assert paired["exec"]["error"] == "CHAT_TOOL_NOT_ALLOWED"
    assert paired["save"]["status"] == "blocked"
    events = _events(response.text)
    assert not any(event["type"] == "tool_start" for event in events)
    assert "/teams" in "".join(event.get("content", "") for event in events)
    assert response.text.endswith("data: [DONE]\n\n")


def test_chat_advertises_and_runs_web_search_with_rag_enabled(app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    requests = []
    calls = []

    def stream(messages, *, tools=None, **kwargs):
        requests.append(messages)
        if len(requests) == 1:
            assert 'web_search' in {tool['function']['name'] for tool in tools}
            assert '不能替代联网检索' in messages[0]['content']
            yield {'tool_calls': [{'id': 'search', 'name': 'web_search', 'arguments': {'query': 'PCA 最新研究'}}]}
        else:
            assert any(m.get('role') == 'tool' and m['tool_call_id'] == 'search' for m in messages)
            yield '搜索结果：https://example.org/research'

    async def retrieve(*args, **kwargs):
        return dict(question='联网搜索 PCA 最新研究', hits=[], mode='empty', topK=5, elapsedMs=0,
                    embedAvailable=False, denseBackend='none')

    monkeypatch.setattr(chat.llm_client, 'stream_llm', stream)
    monkeypatch.setattr(chat.rag_service, 'retrieve_details', retrieve)
    monkeypatch.setattr(chat, 'execute_tool', lambda name, params, **kwargs: calls.append((name, params)) or {
        'success': True, 'results': [{'title': '研究', 'url': 'https://example.org/research'}]})
    response = app_client.post('/api/chat/completions', headers={'X-Space-Key': 'qa-search'},
                               json={'message': '联网搜索 PCA 最新研究', 'rag_enabled': True})
    assert calls == [('web_search', {'query': 'PCA 最新研究'})]
    assert any(e.get('type') == 'tool_start' and e['tool'] == 'web_search' for e in _events(response.text))


@pytest.mark.parametrize("name", ["run_python", "code_review", "demo_echo"])
def test_manual_skill_cannot_bypass_chat_scope(name, app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")

    def unexpected(*args, **kwargs):
        pytest.fail("Chat 越界技能不应调用执行器或 LLM")

    monkeypatch.setattr(chat, "execute_tool", unexpected)
    monkeypatch.setattr(chat.llm_client, "stream_llm", unexpected)
    monkeypatch.setattr(chat, "contextual_query", unexpected)
    monkeypatch.setattr(chat.rag_service, "retrieve_details", unexpected)
    response = app_client.post("/api/chat/completions", headers={"X-Space-Key": "qa-scope"},
                               json={"message": f"/skill {name}", "rag_enabled": True})
    events = _events(response.text)
    assert [event["type"] for event in events] == ["text"]
    assert "/teams" in events[0]["content"]


@pytest.mark.parametrize("name", ["web_search", "arxiv_reader"])
@pytest.mark.parametrize("input_kind", ["message", "messages", "multimodal", "selected"])
def test_manual_search_skill_skips_rag_and_summarizes_results(name, input_kind, app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    executed = []

    def execute(tool, params, *, space_id):
        executed.append((tool, params, space_id))
        return {"success": True, "results": [{"title": "资料", "url": "https://example.org/pca"}]}

    def stream(messages, **kwargs):
        assert any(message.get("role") == "user" and "PCA" in str(message["content"]) for message in messages)
        call = next(message for message in messages if message.get("tool_calls"))["tool_calls"][0]
        assert call["function"]["name"] == name
        assert json.loads(call["function"]["arguments"]) == {"query": "PCA"}
        result = next(message for message in messages if message.get("role") == "tool")
        assert result["tool_call_id"] == call["id"]
        assert json.loads(result["content"])["results"][0]["url"] == "https://example.org/pca"
        yield "已整理查询结果。"

    def unexpected(*args, **kwargs):
        pytest.fail("显式技能不应查询改写或检索本地文档")

    monkeypatch.setattr(chat, "execute_tool", execute)
    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    monkeypatch.setattr(chat, "contextual_query", unexpected)
    monkeypatch.setattr(chat.rag_service, "retrieve_details", unexpected)
    command_name = name.replace('_', '-') if input_kind == 'message' else name
    command = 'PCA' if input_kind == 'selected' else f'/skill {command_name} {{"query":"PCA"}}'
    payload = {"rag_enabled": True, "rag_source_ids": ["source-a"]}
    if input_kind == 'selected':
        payload['skill'] = {'name': name}
    if input_kind == "message":
        payload["message"] = command
    else:
        content = command if input_kind == "messages" else [
            {"type": "text", "text": command},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,IGNORE"}},
        ]
        payload["messages"] = [{"role": "user", "content": content}]
    response = app_client.post("/api/chat/completions", headers={"X-Space-Key": "qa-scope"},
                               json=payload)
    assert response.status_code == 200
    assert executed == [(name, {"query": "PCA"}, "qa-scope")]
    events = _events(response.text)
    assert events[0]["type"] == "tool_start"
    assert not any(event["type"] in {"retrieving", "rag_retrieval"} for event in events)
    assert next(event for event in events if event["type"] == "rag_sources") == {
        "type": "rag_sources", "sources": [], "mode": "off", "enabled": False,
    }
    assert any(event["type"] == "tool_result" and event["result"]["success"] for event in events)
    assert "已整理查询结果" in "".join(event.get("content", "") for event in events)


def test_explicit_chat_creation_ignores_agent_mode_but_honors_forced_approval(app_client, monkeypatch):
    from backend.server import tool_registry
    from scripts.chat_agent_stream import execute_tool

    calls = []

    def create(params, space_id):
        calls.append((params, space_id))
        return {"success": True, "id": "created"}

    monkeypatch.setattr(tool_registry.get_spec("create_note"), "handler", create)
    monkeypatch.setenv("AGENT_APPROVAL_MODE", "strict")
    monkeypatch.delenv("AGENT_REQUIRE_APPROVAL_TOOLS", raising=False)
    chat = importlib.import_module("backend.server.routers.chat")
    rounds = []

    def stream(messages, *, tools=None, **kwargs):
        rounds.append(list(messages))
        if len(rounds) == 1:
            yield {"tool_calls": [{"id": "save", "name": "create_note",
                                  "arguments": {"title": "PCA", "content": "NumPy"}}]}
        else:
            yield "已创建笔记（id: created）。"

    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    response = app_client.post("/api/chat/completions", headers={"X-Space-Key": "qa-scope"},
                               json={"message": "把 PCA 代码保存成笔记"})
    assert calls == [({"title": "PCA", "content": "NumPy"}, "qa-scope")]
    assert any(event.get("result", {}).get("id") == "created" for event in _events(response.text))

    monkeypatch.setenv("AGENT_REQUIRE_APPROVAL_TOOLS", "create_note")
    assert execute_tool("create_note", {"title": "blocked"}, "qa-scope")["blocked"] is True
    assert len(calls) == 1


def test_skill_admin_keeps_workflow_skills(app_client):
    response = app_client.post("/api/skills/code_review/run", headers={"X-Space-Key": "qa-scope"},
                               json={"params": {}})
    assert response.status_code == 200
    assert response.json()["result"]["type"] == "instruction"


@pytest.mark.parametrize("allowed,approved", [(True, True), (True, False), (False, True)])
def test_agent_code_execution_still_requires_scope_and_approval(allowed, approved, isolated_runtime, monkeypatch):
    from backend.server import tool_registry
    agent = importlib.import_module("backend.server.agents.service")
    calls = []
    requests = []

    def execute(params, space_id):
        calls.append((params, space_id))
        return {"success": True, "stdout": "ok"}

    def stream(messages, *, tools=None, **kwargs):
        requests.append({"messages": list(messages), "tools": tools})
        if len(requests) == 1:
            yield {"tool_calls": [{"id": "exec", "name": "run_python", "arguments": {"code": "pass"}}]}
        else:
            yield "处理完成。"

    monkeypatch.setattr(tool_registry.get_spec("run_python"), "handler", execute)
    monkeypatch.setattr(agent.llm_client, "stream_llm", stream)
    monkeypatch.delenv("AGENT_REQUIRE_APPROVAL_TOOLS", raising=False)
    generator = agent.run_role("qa", "运行代码", "qa-scope", approval_mode="strict", node_spec={
        "name": "执行节点", "systemPrompt": "执行明确要求的任务",
        "allowedTools": ["run_python" if allowed else "get_stats"],
    })
    events = []
    try:
        event = next(generator)
        while True:
            events.append(event)
            event = (generator.send(approved) if event["type"] == "__approval_required"
                     else next(generator))
    except StopIteration:
        pass
    assert any(event["type"] == "__approval_required" for event in events) is allowed
    assert bool(calls) is (allowed and approved)
    assert any(event["type"] == "complete" for event in events)
    result = next(json.loads(message["content"]) for message in requests[1]["messages"]
                  if message.get("role") == "tool")
    if allowed and approved:
        assert calls == [({"code": "pass"}, "qa-scope")]
        assert result["stdout"] == "ok"
    else:
        assert result["blocked"] is True
