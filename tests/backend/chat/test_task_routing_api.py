import time

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


def test_chat_task_handoff_and_replay(app_client, monkeypatch):
    from backend.server.agents import service

    client = app_client
    headers = {"X-Space-Key": "routing-workspace"}
    calls = []

    def run_node(node, node_input, space_id, approval_mode, **origin):
        calls.append((node["name"], node_input))
        yield {"type": "complete", "result": {"success": True, "raw_output": "复核记录"}}

    monkeypatch.setattr(service, "run_node", run_node)
    assert client.post("/api/conversations", headers=headers, json={"id": "discussion"}).is_success

    def send(message_id, content, **options):
        assert client.post("/api/conversations/discussion/messages", headers=headers,
                           json={"id": message_id, "role": "user", "content": content}).is_success
        return route(message_id, **options)

    def route(message_id, **options):
        response = client.post("/api/chat/task-routing", headers=headers, json={
            "conversationId": "discussion", "messageId": message_id, **options,
        })
        assert response.is_success, response.text
        return response.json()["routing"]

    assert send("chat", "macro-F1 是什么意思？")["kind"] == "chat"
    project = client.post("/api/projects", headers=headers, json={"name": "检索实验"}).json()["project"]
    saved = send("todo", "记一条待办：复核检索实验的表3")
    assert saved["kind"] == "new" and saved["projectId"] == project["id"]
    assert "runId" not in saved and not calls

    dispatched = send("work", "再用 macro-F1 算一遍")
    assert dispatched["kind"] == "existing" and dispatched["taskId"] == saved["taskId"]
    assert route("work") == dispatched
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        result = client.get("/api/agent/runs/" + dispatched["runId"], headers=headers).json()
        if result["done"]:
            break
        time.sleep(.05)
    assert result["run"]["status"] == "completed", result["run"]
    assert result["primaryOutput"] == "复核记录"
    assert len(calls) == 1 and "复核检索实验的表3" in calls[0][1]
    assert len(client.get("/api/tasks", headers=headers).json()["tasks"]) == 1
    detail = client.get("/api/conversations/discussion", headers=headers).json()["conversation"]
    assert detail["messages"][-1]["metadata"]["taskRouting"] == dispatched
    denied = client.post("/api/chat/task-routing", headers={"X-Space-Key": "unrelated"}, json={
        "conversationId": "discussion", "messageId": "work",
    })
    assert denied.status_code == 404


def test_same_title_clarifies_before_effects(app_client):
    client = app_client
    headers = {"X-Space-Key": "routing-ambiguous"}
    tasks = []
    for name in ("索引实验", "基线实验"):
        project = client.post("/api/projects", headers=headers, json={"name": name}).json()["project"]
        tasks.append(client.post("/api/tasks", headers=headers,
                                 json={"title": "表3复核", "projectId": project["id"]}).json()["task"])
    assert client.post("/api/conversations", headers=headers, json={"id": "new-conversation"}).is_success
    assert client.post("/api/conversations/new-conversation/messages", headers=headers,
                       json={"id": "ambiguous", "role": "user", "content": "继续表3复核"}).is_success
    body = {"conversationId": "new-conversation", "messageId": "ambiguous"}
    path = "/api/chat/task-routing"
    question = client.post(path, headers=headers, json=body).json()["routing"]
    assert question["kind"] == "clarify"
    assert {item["projectName"] for item in question["candidates"]} == {"索引实验", "基线实验"}
    assert not client.get("/api/agent/runs", headers=headers).json()["runs"]
    choice = client.post(path, headers=headers, json={**body, "mode": "existing",
                         "taskId": tasks[1]["id"], "dispatch": False}).json()["routing"]
    assert choice["taskId"] == tasks[1]["id"] and "runId" not in choice
    assert client.post(path, headers=headers, json=body).json()["routing"] == choice


def test_chat_only_cannot_trigger_task_or_other_workspace_writes(app_client, monkeypatch):
    from backend.server.routers import chat

    visible_tools = set()

    def respond(messages, **options):
        visible_tools.update(tool["function"]["name"] for tool in options.get("tools") or [])
        yield "你好"

    monkeypatch.setattr(chat.llm_client, "stream_llm", respond)
    response = app_client.post("/api/chat/completions/stream", headers={"X-Space-Key": "chat-only"}, json={
        "message": "聊一聊", "taskRouted": True, "chatOnly": True,
    })
    assert response.is_success and "你好" in response.text
    assert "get_stats" in visible_tools
    assert visible_tools.isdisjoint({"create_task", "create_note", "create_project"})


def test_router_selects_different_teams_and_binds_real_note_content(app_client, monkeypatch):
    from backend.server.agents import runner

    # Inspect the persisted snapshots delivered to two different team workers.
    starts = []
    monkeypatch.setattr(runner, "_spawn", lambda *args: starts.append(args))
    monkeypatch.setattr(runner, "RUN_CANCEL", {})
    client = app_client
    headers = {"X-Space-Key": "team-routing"}
    assert client.post("/api/conversations", headers=headers, json={"id": "team-chat"}).is_success
    assert client.post("/api/notes", headers=headers, json={"title": "评测条件", "content": "采用固定划分"}).is_success
    for index, (text, team_id) in enumerate((
        ("整理笔记《评测条件》并生成摘要", "builtin-knowledge-synthesis"),
        ("另开一个任务并立即执行：写一份软件规划方案", "builtin-software-planning"),
    )):
        message_id = f"team-{index}"
        assert client.post("/api/conversations/team-chat/messages", headers=headers,
                           json={"id": message_id, "role": "user", "content": text}).is_success
        response = client.post("/api/chat/task-routing", headers=headers, json={
            "conversationId": "team-chat", "messageId": message_id,
        })
        assert response.is_success, response.text
        assert response.json()["routing"]["teamId"] == team_id
    assert len(starts) == 2
    assert starts[0][-1]["entities"][0]["content"] == "采用固定划分"
