import importlib
import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]
HEADERS = {"X-Space-Key": "local-skills"}
TOOL = "codex-review-evidence"


@pytest.fixture
def local_skill(app_client, tmp_path, monkeypatch):
    from backend.server import skills_bridge
    from backend.server.core import config

    packages = tmp_path / "codex-skills"
    folder = packages / "review-evidence"
    (folder / "references").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: review-evidence\ndescription: Review evidence.\n---\nConsult references/check.md.",
        encoding="utf-8",
    )
    (folder / "references" / "check.md").write_text("Record the evidence page.", encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(skills_bridge, "_REGISTRY", {})
    monkeypatch.setattr(skills_bridge, "_GENERATION", "")
    monkeypatch.setattr(skills_bridge, "_external_roots", lambda: [("codex", packages)])
    assert app_client.post("/api/skills/reload").status_code == 200
    assert app_client.post(f"/api/skills/{TOOL}/enabled", json={"enabled": True}).status_code == 200
    return folder


@pytest.mark.parametrize("invocation", ["tag", "slash", "automatic"])
def test_skill_and_references_stay_in_tool_messages_and_use_current_scope(
    invocation, app_client, local_skill, monkeypatch,
):
    chat = importlib.import_module("backend.server.routers.chat")
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    response = app_client.put(f"/api/conversations/{cid}/expert", headers=HEADERS,
                              json={"config": {"toolNames": [TOOL, "get_stats"]}})
    assert response.status_code == 200
    commands = app_client.get(f"/api/chat/commands?conversationId={cid}", headers=HEADERS).json()["commands"]
    command, = commands
    assert (command["title"], command["name"], command["command"]) == (TOOL, TOOL, f"/skill {TOOL}")

    def stream(messages, *, tools=None):
        assert {tool["function"]["name"] for tool in tools} == {TOOL, "get_stats"}
        assert all("references/check.md" not in item["content"] and "Record the evidence page" not in item["content"]
                   for item in messages if item["role"] == "system")
        results = [json.loads(item["content"]) for item in messages if item["role"] == "tool"]
        if not results:
            assert invocation == "automatic"
            yield {"tool_calls": [{"id": "load", "name": TOOL, "arguments": {}}]}
        elif len(results) == 1:
            assert "references/check.md" in results[0]["instructions"]
            yield {"tool_calls": [{"id": "reference", "name": TOOL, "arguments": {"reference": "references/check.md"}}]}
        elif len(results) == 2:
            assert results[1]["content"] == "Record the evidence page."
            yield {"tool_calls": [{"id": "stats", "name": "get_stats", "arguments": {}}]}
        else:
            yield "Reviewed the evidence."

    monkeypatch.setattr(chat.llm_client, "stream_llm", stream)
    payload = {"message": "Review evidence from this page", "conversationId": cid}
    if invocation == "tag":
        payload["skill"] = {"name": TOOL}
    elif invocation == "slash":
        payload["message"] = f"/skill {TOOL} Review evidence from this page"
    response = app_client.post("/api/chat/completions", headers=HEADERS, json=payload)
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
    assert [event["tool"] for event in events if event["type"] == "tool_start"] == [TOOL, TOOL, "get_stats"]
    assert any(event.get("content") == "Reviewed the evidence." for event in events)


def test_removing_skill_preserves_snapshots_and_blocks_execution(app_client, local_skill, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    template = app_client.post("/api/conversations/expert-templates", headers=HEADERS,
                               json={"toolNames": [TOOL]}).json()["template"]
    expert_endpoint = f"/api/conversations/{cid}/expert"
    assert app_client.put(expert_endpoint, headers=HEADERS, json={"templateId": template["id"]}).status_code == 200
    (local_skill / "SKILL.md").unlink()
    assert app_client.post("/api/skills/reload").status_code == 200
    assert app_client.get(f"/api/chat/commands?conversationId={cid}", headers=HEADERS).json()["commands"] == []
    assert app_client.put(expert_endpoint, headers=HEADERS, json={"templateId": template["id"]}).status_code == 200
    monkeypatch.setattr(chat, "execute_tool", lambda *a, **kw: pytest.fail("removed skill executed"))
    response = app_client.post("/api/chat/completions", headers=HEADERS,
                               json={"conversationId": cid, "skill": {"name": TOOL}, "message": "Review"})
    assert response.status_code == 200 and "/teams" in response.text
