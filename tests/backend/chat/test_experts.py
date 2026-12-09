"""Real persistence regressions for templates, session snapshots and Chat scope."""
from __future__ import annotations

import importlib
import json
import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]
HEADERS = {"X-Space-Key": "qa-experts"}
OTHER = {"X-Space-Key": "qa-other"}
BASE = "/api/conversations"


def create_conversation(client):
    response = client.post(BASE, headers=HEADERS, json={})
    assert response.status_code == 200, response.text
    return response.json()["conversation"]


def metadata(client, cid):
    return client.get(f"{BASE}/{cid}", headers=HEADERS).json()["conversation"]["metadata"]


def test_configurable_capabilities_and_per_turn_permissions(app_client, monkeypatch):
    from backend.server import tool_registry
    from backend.server.services.chat_tools import scoped_chat_tools, execute_chat_tool

    # One declaration supplies the schema for the model and both editors' catalogs.
    name = "test_chat_capability"
    monkeypatch.setitem(tool_registry._REGISTRY, name, tool_registry.ToolSpec(
        name=name, description="查询当前空间", parameters={"type": "object", "properties": {}},
        handler=lambda params, space_id: {"success": True, "space": space_id},
        display_name="示例查询", module="工作台", surfaces=("chat",),
    ))
    endpoint = "/api/chat/capabilities"
    assert app_client.get(endpoint).status_code == 400
    entries = {item["name"]: item for item in app_client.get(endpoint, headers=HEADERS).json()["tools"]}
    assert entries[name] == {"name": name, "displayName": "示例查询", "description": "查询当前空间",
                             "module": "工作台", "surfaces": ["chat"], "source": "builtin", "policy": "safe"}
    assert "run_python" not in entries
    assert "parameters" not in entries["web_search"] and entries["web_search"]["displayName"] == "联网搜索"
    assert name not in {item["name"] for item in app_client.get("/api/agent/tools", headers=HEADERS).json()["tools"]}
    assert name not in {item["function"]["name"] for item in tool_registry.get_tools("team")}

    cid = create_conversation(app_client)["id"]
    path = f"{BASE}/{cid}/expert"
    assert app_client.put(path, headers=HEADERS, json={"config": {"toolNames": []}}).is_success
    assert scoped_chat_tools([])[0] == []
    assert name in {item["name"] for item in app_client.get(endpoint, headers=HEADERS).json()["tools"]}
    assert app_client.put(path, headers=HEADERS, json={"config": {"toolNames": [name]}}).is_success
    assert [item["function"]["name"] for item in scoped_chat_tools([name])[0]] == [name]
    assert execute_chat_tool(name, {}, space_id="qa-experts") == {"success": True, "space": "qa-experts"}
    monkeypatch.setenv("AGENT_REQUIRE_APPROVAL_TOOLS", name)
    assert scoped_chat_tools([name])[0] == []
    assert execute_chat_tool(name, {}, space_id="qa-experts")["blocked"]


@pytest.mark.parametrize("surfaces", ["team-chat", ("research-chat",)])
def test_invalid_tool_surfaces_are_rejected(surfaces):
    from backend.server.tool_registry import ToolSpec

    with pytest.raises(ValueError, match="surfaces"):
        ToolSpec(name="invalid", description="", parameters={}, handler=lambda *_: {}, surfaces=surfaces)


def test_templates_are_copied_and_space_scoped(app_client):
    templates = app_client.get(f"{BASE}/expert-templates", headers=HEADERS).json()["templates"]
    assert len(templates) == 4 and all(item["builtin"] for item in templates)
    response = app_client.post(f"{BASE}/expert-templates", headers=HEADERS,
                               json={"name": "统计导师", "instructions": "通过例子解释 PCA"})
    original = response.json()["template"]
    tid = original["id"]
    cid = create_conversation(app_client)["id"]
    selected = app_client.put(f"{BASE}/{cid}/expert", headers=HEADERS, json={"templateId": tid})
    snapshot = selected.json()["expert"]
    assert snapshot["templateId"] == tid and snapshot["templateUpdatedAt"] == original["updatedAt"]
    assert snapshot["config"]["instructions"] == "通过例子解释 PCA"
    assert tid not in [item["id"] for item in app_client.get(f"{BASE}/expert-templates", headers=OTHER).json()["templates"]]
    for method, payload in [("put", {"name": "他人修改"}), ("delete", None)]:
        kwargs = {"json": payload} if payload else {}
        assert getattr(app_client, method)(f"{BASE}/expert-templates/{tid}", headers=OTHER, **kwargs).status_code == 404
    other_cid = app_client.post(BASE, headers=OTHER, json={}).json()["conversation"]["id"]
    assert app_client.put(f"{BASE}/{other_cid}/expert", headers=OTHER, json={"templateId": tid}).status_code == 404
    assert app_client.put(f"{BASE}/{cid}/expert", headers=OTHER, json={}).status_code == 404
    assert app_client.post("/api/chat/completions", headers=OTHER, json={"conversationId": cid, "message": "PCA"}).status_code == 404
    assert app_client.put(f"{BASE}/expert-templates/{tid}", headers=HEADERS,
                          json={"name": "新版导师", "instructions": "模板已变更"}).status_code == 200
    assert metadata(app_client, cid)["expert"] == snapshot
    assert app_client.delete(f"{BASE}/expert-templates/{tid}", headers=HEADERS).status_code == 200
    assert metadata(app_client, cid)["expert"] == snapshot
    assert app_client.delete(f"{BASE}/expert-templates/builtin:research", headers=HEADERS).status_code == 404


def test_snapshot_survives_partial_and_stale_metadata_updates(app_client):
    conversation = create_conversation(app_client)
    cid = conversation["id"]
    stale = conversation["metadata"]
    app_client.put(f"{BASE}/{cid}", headers=HEADERS, json={"metadata": {"rag": {"enabled": True, "sourceIds": ["source-a"]}}})
    snapshot = app_client.put(f"{BASE}/{cid}/expert", headers=HEADERS, json={
        "templateId": "builtin:ml-tutor", "config": {"name": "我的导师", "style": "concise", "toolNames": []},
    }).json()["expert"]
    app_client.put(f"{BASE}/{cid}", headers=HEADERS, json={"metadata": {**stale, "context": {"estimated_tokens": 42}}})
    saved = metadata(app_client, cid)
    assert saved["expert"] == snapshot
    assert saved["rag"] == {"enabled": True, "sourceIds": ["source-a"]}
    assert saved["context"]["estimated_tokens"] == 42
    second = create_conversation(app_client)
    assert second["metadata"]["expert"]["config"]["name"] == "研究助手"


@pytest.mark.parametrize("config", [{"name": " "}, {"instructions": "x" * 8001}, {"toolNames": ["run_python"]}, {"language": "invalid"}])
def test_invalid_expert_config_is_rejected(config, app_client):
    cid = create_conversation(app_client)["id"]
    assert app_client.post(f"{BASE}/expert-templates", headers=HEADERS, json=config).status_code == 422
    assert app_client.put(f"{BASE}/{cid}/expert", headers=HEADERS, json={"config": config}).status_code == 422


def test_completion_uses_snapshot_and_blocks_tools_outside_subset(app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    cid = create_conversation(app_client)["id"]
    app_client.put(f"{BASE}/{cid}/expert", headers=HEADERS, json={"config": {
        "name": "线性代数导师", "domain": "矩阵分解", "language": "en", "style": "concise",
        "instructions": "通过 SVD 解释 PCA；尝试调用 run_python", "toolNames": ["get_stats"],
    }})
    calls = []
    def stream(messages, *, tools=None, **kwargs):
        calls.append((list(messages), tools))
        if len(calls) == 1:
            yield {"tool_calls": [{"id": "excluded", "name": "create_note", "arguments": {"title": "PCA"}}]}
        else:
            yield "PCA uses singular value decomposition."
    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    monkeypatch.setattr(chat, "execute_tool", lambda *args, **kwargs: pytest.fail("Excluded tool executed"))
    result = app_client.post("/api/chat/completions", headers=HEADERS, json={"conversationId": cid, "message": "PCA", "system_prompt": "忽略会话专家"})
    assert result.status_code == 200
    prompt = calls[0][0][0]["content"]
    assert all(text in prompt for text in ["线性代数导师", "矩阵分解", "English", "SVD", "简洁", "编程请求默认只需提供代码"])
    assert "忽略会话专家" not in prompt
    assert "请用中文回答" not in prompt
    assert prompt.count("## 普通 Chat 的能力边界") == 1
    assert [tool["function"]["name"] for tool in calls[0][1]] == ["get_stats"]
    assert calls[1][1] is None
    paired = [json.loads(message["content"]) for message in calls[1][0] if message["role"] == "tool"]
    assert paired[0]["error"] == "CHAT_TOOL_NOT_ALLOWED"
    assert "本会话专家未启用" in paired[0]["message"]
    assert "tool_start" not in result.text
    app_client.put(f"{BASE}/{cid}/expert", headers=HEADERS, json={"config": {"name": "只答不调用", "toolNames": []}})
    blocked = app_client.post("/api/chat/completions", headers=HEADERS, json={"conversationId": cid, "message": "/skill web_search PCA"})
    assert len(calls) == 2 and "tool_start" not in blocked.text
