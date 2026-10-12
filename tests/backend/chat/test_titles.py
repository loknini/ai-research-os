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
    assert requests[0][1] == {"temperature": 0.2, "max_tokens": 80, "timeout": 12}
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


@pytest.mark.parametrize("output", [None, "一行\n另一行", "标题太长" * 20])
def test_invalid_summary_keeps_placeholder(output, app_client, monkeypatch):
    from backend.server.services import conversation_titles

    conversation_id = _conversation(app_client)
    monkeypatch.setattr(conversation_titles.llm_client, "call_llm", lambda *args, **kwargs: output)
    result = app_client.post(f"/api/conversations/{conversation_id}/summarize-title", headers=HEADERS, json={}).json()
    assert result["success"] is False and result["error"] == "TITLE_UNAVAILABLE"
    assert app_client.get(f"/api/conversations/{conversation_id}", headers=HEADERS).json()["conversation"]["title"] == "新对话"
