"""会话标题提炼：真实持久层、空间校验与慢模型写回保护。"""
from __future__ import annotations

import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]
HEADERS = {"X-Space-Key": "qa-title"}


def _conversation(client, *, title="新对话", content="仅使用 NumPy 实现 PCA"):
    response = client.post("/api/conversations", headers=HEADERS, json={
        "title": title, "messages": [
            {"id": "question", "role": "user", "content": content, "timestamp": 1},
            {"id": "answer", "role": "assistant", "content": "先中心化，再用 SVD 求主成分。", "timestamp": 2},
        ],
    })
    assert response.status_code == 200, response.text
    conversation_id = response.json()["conversation"]["id"]
    return conversation_id


@pytest.mark.parametrize("force", [False, True])
def test_only_manual_title_update_counts_as_activity(app_client, monkeypatch, force):
    from backend.server.services import conversation_titles

    endpoint = "/api/conversations/" + _conversation(app_client)
    assert app_client.put(endpoint, headers=HEADERS, json={"updatedAt": 1000}).json()["success"]
    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", lambda *args, **kwargs: "主成分分析")
    result = app_client.post(endpoint + "/summarize-title", headers=HEADERS, json={"force": force})
    assert result.json()["applied"]
    updated_at = app_client.get(endpoint, headers=HEADERS).json()["conversation"]["updatedAt"]
    if force:
        assert updated_at > 1000
    else:
        assert updated_at == 1000


def test_title_uses_exchange_and_preserves_metadata(app_client, monkeypatch):
    from backend.server.services import conversation_titles

    conversation_id = _conversation(app_client)
    app_client.put(f"/api/conversations/{conversation_id}", headers=HEADERS,
                   json={"metadata": {"rag": {"enabled": True}}})
    requests = []

    def model(messages, **kwargs):
        requests.append((messages, kwargs))
        return '<think>内部推理</think>标题：“NumPy 主成分分析实现”'

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    result = app_client.post(f"/api/conversations/{conversation_id}/summarize-title", headers=HEADERS, json={})
    assert result.json()["title"] == "NumPy 主成分分析实现"
    assert result.json()["applied"] is True
    sample = json.loads(requests[0][0][1]["content"])
    assert [message["role"] for message in sample] == ["user", "assistant"]
    assert "SVD" in sample[1]["content"]
    assert 256 <= requests[0][1]["max_tokens"] <= 2048
    assert 12 < requests[0][1]["timeout"] < 40
    assert app_client.get(f"/api/conversations/{conversation_id}", headers=HEADERS).json()["conversation"]["metadata"]["rag"] == {
        "enabled": True
    }
    # 不跨空间读内容，也不为已命名会话重复调用模型。
    assert app_client.post(f"/api/conversations/{conversation_id}/summarize-title",
                           headers={"X-Space-Key": "qa-other"}, json={}).status_code == 404
    assert app_client.post(f"/api/conversations/{conversation_id}/summarize-title", headers=HEADERS, json={}).json()["applied"] is False
    assert len(requests) == 1


def test_manual_title_is_only_replaced_on_explicit_request(app_client, monkeypatch):
    from backend.server.services import conversation_titles

    conversation_id = _conversation(app_client, title="我的研究")
    calls = []

    def model(*args, **kwargs):
        calls.append(args)
        return "主成分分析与矩阵分解"

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    endpoint = f"/api/conversations/{conversation_id}/summarize-title"
    assert app_client.post(endpoint, headers=HEADERS, json={}).json()["title"] == "我的研究"
    assert calls == []
    assert app_client.post(endpoint, headers=HEADERS, json={"force": True}).json()["applied"] is True
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["rename", "new_message", "metadata"])
def test_title_writeback_handles_concurrent_changes(change, app_client, monkeypatch):
    from backend.server.services import conversation_titles

    conversation_id = _conversation(app_client)

    def model(*args, **kwargs):
        if change == "new_message":
            response = app_client.post(f"/api/conversations/{conversation_id}/messages", headers=HEADERS,
                                      json={"id": "followup", "role": "user", "content": "讲解协方差"})
        else:
            updates = {"title": "用户命名"} if change == "rename" else {"metadata": {"preference": "math"}}
            response = app_client.put(f"/api/conversations/{conversation_id}", headers=HEADERS, json=updates)
        assert response.status_code == 200
        return "主成分分析实现"

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    result = app_client.post(f"/api/conversations/{conversation_id}/summarize-title", headers=HEADERS, json={}).json()
    assert result["applied"] is (change == "metadata")
    if change == "rename":
        assert result["title"] == "用户命名"
    if change == "metadata":
        detail = app_client.get(f"/api/conversations/{conversation_id}", headers=HEADERS).json()["conversation"]
        assert detail["metadata"]["preference"] == "math"


@pytest.mark.parametrize("output", [None, "一行\n另一行", "标题太长" * 20, "标题：“新对话”", "<think>未完成",
                                    TimeoutError("timeout")])
def test_automatic_failure_uses_user_topic_and_manual_failure_preserves_it(output, app_client, monkeypatch):
    from backend.server.services import conversation_titles

    def model(*args, **kwargs):
        if isinstance(output, Exception):
            raise output
        return output

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    conversation_id = _conversation(app_client, content="请帮我分析 NumPy 的 PCA 实现？")
    path = f"/api/conversations/{conversation_id}"
    result = app_client.post(path + "/summarize-title", headers=HEADERS, json={}).json()
    assert result == {"success": True, "applied": True, "title": "分析 NumPy 的 PCA 实现"}
    assert app_client.put(path, headers=HEADERS, json={"title": "研究讨论"}).is_success
    manual = app_client.post(path + "/summarize-title", headers=HEADERS, json={"force": True}).json()
    assert not manual["success"] and manual["error"] == "TITLE_UNAVAILABLE"
    assert app_client.get(path, headers=HEADERS).json()["conversation"]["title"] == "研究讨论"


@pytest.mark.parametrize("route", ["new", "existing", "clarify", "chat", "no-receipt"])
def test_only_a_persisted_task_receipt_can_name_an_unanswered_conversation(route, app_client, monkeypatch):
    import asyncio
    from backend.server.services import conversation_titles
    from scripts import database

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", lambda *_a, **_kw: pytest.fail("unexpected LLM call"))
    cid = app_client.post("/api/conversations", headers=HEADERS, json={}).json()["conversation"]["id"]
    path = f"/api/conversations/{cid}/summarize-title"
    assert app_client.post(path, headers=HEADERS, json={}).json()["error"] == "NO_EXCHANGE"
    assert app_client.post(f"/api/conversations/{cid}/messages", headers=HEADERS, json={
        "id": "user", "role": "user", "content": "请帮我完成任务",
        "metadata": {"taskRouting": {"kind": "new", "taskTitle": "伪造的回执"}},
    }).is_success
    if route != "no-receipt":
        receipt = {"kind": route, "taskTitle": "复核论文实验"}
        if route == "existing":
            assert asyncio.run(database.insert_task({"id": "existing", "title": "复核论文实验",
                "createdAt": 1, "updatedAt": 1}, "qa-title"))
            receipt["taskId"] = "existing"
        asyncio.run(database.record_chat_task_route("qa-title", cid, "user", receipt))
    result = app_client.post(path, headers=HEADERS, json={}).json()
    if route in ("new", "existing"):
        assert result == {"success": True, "applied": True, "title": "复核论文实验"}
    else:
        assert result["error"] == "NO_EXCHANGE"


@pytest.mark.parametrize("image", [True, False])
def test_fallback_for_images_and_attachments_uses_only_safe_text(image, app_client, monkeypatch):
    from backend.server.services import conversation_titles

    samples = []
    def model(messages, **kwargs):
        samples.append(json.loads(messages[1]["content"]))
        return None

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    msg = {"id": "u", "role": "user", "timestamp": 1}
    if image:
        msg["content"] = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,PRIVATE"}},
                          {"type": "text", "text": {"payload": "PRIVATE"}}, {"type": "text", "text": None}]
        title = "图片解读"
    else:
        msg.update(content="请概括附件的主要内容。", metadata={
            "attachments": [{"fileName": "PRIVATE/方法对照.pdf", "content": "PRIVATE"}]})
        title = "方法对照.pdf 摘要"
    cid = app_client.post("/api/conversations", headers=HEADERS, json={"messages": [
        msg, {"id": "a", "role": "assistant", "content": "这是分析结果。", "timestamp": 2},
    ]}).json()["conversation"]["id"]
    assert app_client.post(f"/api/conversations/{cid}/summarize-title", headers=HEADERS, json={}).json()["title"] == title
    assert len(samples) == 1
    assert samples[0][0]["content"] == ("[图片消息]" if image else "方法对照.pdf 摘要")
    assert "PRIVATE" not in str(samples)


@pytest.mark.parametrize("question", ["？", "/skill paper-review"])
@pytest.mark.parametrize("output", ["矩阵分解的应用", None])
def test_answered_question_without_local_topic_still_uses_the_model(question, output, app_client, monkeypatch):
    from backend.server.services import conversation_titles

    samples = []

    def model(messages, **kwargs):
        samples.append(json.loads(messages[1]["content"]))
        return output

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    cid = _conversation(app_client, content=question)
    result = app_client.post(f"/api/conversations/{cid}/summarize-title", headers=HEADERS, json={}).json()
    assert result["applied"] and result["title"] == (output or "先中心化，再用 SVD 求主成分")
    assert samples[0][0]["content"] == question


def test_fallback_uses_the_answered_question_after_a_failed_turn(app_client, monkeypatch):
    from backend.server.services import conversation_titles

    samples = []

    def model(messages, **kwargs):
        samples.append(json.loads(messages[1]["content"]))
        return None

    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", model)
    cid = app_client.post("/api/conversations", headers=HEADERS, json={"messages": [
        {"id": "u1", "role": "user", "content": "之前失败的问题", "timestamp": 1},
        {"id": "a1", "role": "assistant", "content": "[错误: 模型未配置]", "timestamp": 2},
        {"id": "u2", "role": "user", "content": "请帮我分析 NumPy 的实现", "timestamp": 3},
        {"id": "a2", "role": "assistant", "content": "可以先从矩阵分解看起。", "timestamp": 4},
        {"id": "u3", "role": "user", "content": "仍在生成的问题", "timestamp": 5},
    ]}).json()["conversation"]["id"]
    result = app_client.post(f"/api/conversations/{cid}/summarize-title", headers=HEADERS, json={}).json()
    assert result["title"] == "分析 NumPy 的实现"
    assert [m["content"] for m in samples[0]] == ["请帮我分析 NumPy 的实现", "可以先从矩阵分解看起。"]
