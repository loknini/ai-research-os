"""Exercise normal chat routing, SSE, saved branch references and library links together."""
import asyncio
import json

import pytest

from backend.server.routers import chat
from scripts import database


pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.mark.parametrize(("rag_enabled", "skill_entry"), [
    (False, None), (True, None), (True, "selection"), (True, "slash"),
])
def test_read_papers_then_find_note_on_the_same_branch(app_client, monkeypatch, rag_enabled, skill_entry):
    space = "qa-library"
    headers = {"X-Space-Key": space}
    conversation_id = "library-thread"
    assert app_client.post("/api/conversations", headers=headers, json={"id": conversation_id}).is_success
    message_path = f"/api/conversations/{conversation_id}/messages"

    def add_paper(index):
        assert asyncio.run(database.insert_paper({
            "id": f"p{index}", "arxivId": f"arxiv-{index}", "title": f"Paper {index}",
            "authors": ["Chen"], "abstract": f"Method M{index} reduces variance.",
            "publishedDate": "2025-01-01", "pdfUrl": "", "addedAt": index,
        }, space))

    for index in range(7):
        add_paper(index)
    note = app_client.post("/api/notes", headers=headers, json={
        "title": "实验记录", "content": "我用 M5 复核了噪声实验。", "type": "note",
    }).json()["note"]

    questions = ["列出我最近加入的五篇论文。", "第二篇讲了什么？", "我以前在哪篇笔记里讨论过这个方法？"]
    expected_tools = ["list_library_papers", "read_library_paper", "search_library_notes"]
    arguments = [{"limit": 5}, {"id": "p5"}, {"query": "M5"}]
    answers = ["已按加入时间列出五篇。", "根据作者摘要，M5 用来降低方差。", "在实验记录中讨论过 M5。"]
    if skill_entry:
        skill = asyncio.run(database.create_personal_skill(space, name="证据评审", description="梳理论文证据",
                                                           instructions="先标明证据来自正文还是摘要。"))
        selector = "personal:" + skill["id"]

    def llm_turn(messages, *, tools=None, **_):
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if skill_entry == "slash":
            question = question.removeprefix(f"/skill {selector} ")
        index = questions.index(question)
        tool = expected_tools[index]
        results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
        if skill_entry and index == 1:
            assert results[0]["instructions"] == skill["instructions"] and results[0]["version"] == 1
            assert skill["instructions"] not in messages[0]["content"]
        if not results or results[-1].get("type") == "instruction":
            assert tool in {t["function"]["name"] for t in tools}
            if index > 0:
                context = messages[0]["content"]
                assert context.index('"p6"') < context.index('"p5"')
                assert '"p7"' not in context
            if index == 2:
                assert "focusPaper" in context and answers[1] in [m["content"] for m in messages]
            yield {"tool_calls": [{"id": "lookup", "name": tool, "arguments": arguments[index]}]}
            return
        result = json.loads(messages[-1]["content"])
        assert result["success"]
        if index == 1:
            assert result["paper"]["abstract"] == "Method M5 reduces variance."
            assert result["paper"]["evidenceSource"] == "abstract"
        yield answers[index]

    monkeypatch.setattr(chat.llm_client, "stream_llm", llm_turn)
    monkeypatch.setattr(chat.rag_service, "retrieve_details", lambda *_a, **_k: pytest.fail("catalog used global RAG"))
    history = []
    for index, question in enumerate(questions):
        if skill_entry == "slash" and index == 1:
            question = f"/skill {selector} {question}"
        user_id = f"user-{index}"
        response = app_client.post(message_path, headers=headers, json={
            "id": user_id, "parentId": f"answer-{index - 1}" if index else None,
            "role": "user", "content": question,
        })
        assert response.is_success, response.text
        # The composer submits explicit skill choices directly to chat.
        if not (skill_entry and index == 1):
            receipt = app_client.post("/api/chat/task-routing", headers=headers, json={
                "conversationId": conversation_id, "messageId": user_id,
            }).json()["routing"]
            assert receipt["kind"] == "chat"
        history.append({"role": "user", "content": question})
        response = app_client.post("/api/chat/completions/stream", headers=headers, json={
            "messages": history, "conversationId": conversation_id, "userMessageId": user_id,
            "taskRouted": not (skill_entry and index == 1), "rag_enabled": rag_enabled,
            **({"skill": {"name": selector}} if skill_entry == "selection" and index == 1 else {}),
        })
        assert response.is_success, response.text
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
        expected = [expected_tools[index]]
        if skill_entry and index == 1:
            expected.insert(0, "read_personal_skill")
        assert [e["tool"] for e in events if e["type"] == "tool_start"] == expected
        refs = next(e["references"] for e in events if e["type"] == "workspace_refs")
        if index == 0:
            assert [paper["id"] for paper in refs["papers"]] == ["p6", "p5", "p4", "p3", "p2"]
            add_paper(7)  # A new import must not change the meaning of “second”.
        elif index == 1:
            assert refs["focusPaper"]["id"] == "p5"
        else:
            assert refs["notes"][0]["id"] == note["id"]
            assert "M5" in refs["notes"][0]["excerpt"]
        text = "".join(e["content"] for e in events if e["type"] == "text")
        assert text == answers[index]
        history.append({"role": "assistant", "content": text})
        assert app_client.post(message_path, headers=headers, json={
            "id": f"answer-{index}", "parentId": user_id, **history[-1], "metadata": {"workspaceRefs": refs},
        }).is_success

    params = {"paperId": "p5"}
    assert app_client.get("/api/papers/record", params=params, headers=headers).json()["paper"]["id"] == "p5"
    assert app_client.get("/api/papers/record", params=params, headers={"X-Space-Key": "different-space"}).status_code == 404
