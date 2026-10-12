from __future__ import annotations

import asyncio
import importlib
import json

import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]
HISTORY = [
    {"role": "user", "content": "什么是 PCA？"},
    {"role": "assistant", "content": "PCA（主成分分析）包括中心化、协方差计算、特征分解和投影。"},
    {"role": "user", "content": "仅使用 numpy 实现 PCA。"},
    {"role": "assistant", "content": "```python\n" + "long_code\n" * 1000 + "```"},
]
QUESTION = "我想知道每一步的计算公式是什么？"


def test_followup_query_is_used_by_retrieval_and_reported(app_client, monkeypatch):
    chat = importlib.import_module("backend.server.routers.chat")
    rewrite = importlib.import_module("backend.server.services.chat_retrieval")
    calls = []

    def llm(messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        assert len(payload["history"]) == 4
        assert "long_code" not in messages[-1]["content"]
        assert "PCA" in messages[-1]["content"]
        assert kwargs["timeout"] == 4
        return '```json\n' + json.dumps({"query": "PCA 主成分分析每一步的计算公式是什么？"}) + '\n```'

    async def retrieve(space_id, question, **kwargs):
        calls.append((space_id, question, kwargs))
        return dict(question=question, hits=[], mode="empty", elapsedMs=3, topK=5,
                    embedAvailable=False, denseBackend="none")

    monkeypatch.setattr(type(rewrite.llm_client), "configured", property(lambda _: True))
    monkeypatch.setattr(rewrite.llm_client, "call_llm", llm)
    monkeypatch.setattr(chat.llm_client, "stream_llm", lambda *args, **kwargs: iter(["PCA 公式..."]))
    monkeypatch.setattr(chat.rag_service, "retrieve_details", retrieve)
    response = app_client.post("/api/chat/completions", headers={"X-Space-Key": "qa-query"}, json={
        "messages": HISTORY + [{"role": "user", "content": [{"type": "text", "text": QUESTION},
                                                               {"type": "image_url", "image_url": {"url": "data:image/png;base64,IGNORE"}}]}],
        "rag_enabled": True, "rag_source_ids": ["source-a"],
    })
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: {')]
    retrieval = next(e["retrieval"] for e in events if e["type"] == "rag_retrieval")
    assert calls == [("qa-query", "PCA 主成分分析每一步的计算公式是什么？", {"top_k": 5, "source_ids": ["source-a"]})]
    assert retrieval["question"] == QUESTION
    assert retrieval["queryStrategy"] == "rewritten"
    assert retrieval["searchQuery"] == calls[0][1]
    assert "IGNORE" not in json.dumps(retrieval)


@pytest.mark.parametrize("answer", [None, "不是JSON", '{"query":""}', '{"query":123}'])
def test_failed_rewrite_retains_context(monkeypatch, answer):
    rewrite = importlib.import_module("backend.server.services.chat_retrieval")
    monkeypatch.setattr(type(rewrite.llm_client), "configured", property(lambda _: True))
    monkeypatch.setattr(rewrite.llm_client, "call_llm", lambda *args, **kwargs: answer)
    result = asyncio.run(rewrite.contextual_query(HISTORY, QUESTION))
    assert result["queryStrategy"] == "context_fallback"
    assert "PCA" in result["searchQuery"] and QUESTION in result["searchQuery"]
    assert len(result["searchQuery"]) < 1000


@pytest.mark.parametrize("question", ["什么是随机森林？", "换个话题，为什么决策树会过拟合？"])
def test_self_contained_or_new_topic_does_not_rewrite(monkeypatch, question):
    rewrite = importlib.import_module("backend.server.services.chat_retrieval")
    monkeypatch.setattr(rewrite.llm_client, "call_llm", lambda *args, **kwargs: pytest.fail("unnecessary LLM call"))
    assert asyncio.run(rewrite.contextual_query(HISTORY, question))["searchQuery"] == question
