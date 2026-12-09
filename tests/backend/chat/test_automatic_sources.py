import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.mark.parametrize(("question", "saved", "expected"), [
    ("解释 PCA 的计算步骤", {}, []),
    ("我的实验记录里怎么计算 PCA？", {}, [None]),
    ("我的实验记录里怎么计算 PCA？", {"enabled": True, "sourceIds": ["selected"]}, [["selected"]]),
    ("我的实验记录里怎么计算 PCA？", {"enabled": True, "sourceIds": []}, []),
    ("我的实验记录里怎么计算 PCA？", {"enabled": False}, []),
    ("只查这个项目的文档，有哪些公式？", {}, []),
    ("只查这个项目的文档，有哪些公式？", {"enabled": True, "sourceIds": ["selected"]}, [["selected"]]),
    ("这次不用我的资料，解释 PCA", {}, []),
    ("只看刚上传的PDF，总结实验", {}, []),
])
def test_auto_retrieval_scope(app_client, monkeypatch, question, saved, expected):
    from backend.server.routers import chat

    headers = {"X-Space-Key": "source-scope"}
    cid = app_client.post("/api/conversations", headers=headers, json={}).json()["conversation"]["id"]
    assert app_client.put(f"/api/conversations/{cid}", headers=headers, json={"metadata": {"rag": saved}}).is_success
    calls = []
    model = []

    async def retrieve(space_id, query, *, top_k, source_ids):
        calls.append(source_ids)
        return {"question": query, "hits": [], "mode": "empty", "elapsedMs": 0}

    def answer(messages, *, tools=None):
        model.append((messages, tools))
        yield "回答"

    monkeypatch.setattr(chat.llm_client, "stream_llm", answer)
    monkeypatch.setattr(chat.rag_service, "retrieve_details", retrieve)
    monkeypatch.setattr(chat, "memory_prompt", lambda *_: "PRIVATE_MEMORY")
    response = app_client.post("/api/chat/completions/stream", headers=headers, json={
        "conversationId": cid, "rag_auto": True, "rag_enabled": True,
        "messages": [{"role": "assistant", "content": "HISTORICAL_MATERIAL"}, {"role": "user", "content": question}],
    })
    assert response.is_success
    assert calls == expected
    if "这个项目" in question and not saved:
        assert not model and "文档来源" in response.text
    elif question.startswith(("只", "这次不用")):
        messages, tools = model[0]
        assert "PRIVATE_MEMORY" not in str(messages) and "HISTORICAL_MATERIAL" not in str(messages)
        assert {tool["function"]["name"] for tool in tools or []} <= {"create_note", "create_task", "create_project"}
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
    assert bool(expected) == any(event["type"] == "retrieving" for event in events)


def test_followup_keeps_grounded_topic_and_attachments():
    from backend.server.services.chat_retrieval import indexed_scope, needs_indexed_documents, turn_attachment_ids
    from backend.server.services.task_routing import is_plain_chat

    history = [{"role": "user", "content": "查一下知识库里的 PCA 公式"}, {"role": "assistant", "content": "已找到公式"},
               {"role": "user", "content": "每一步如何计算？"}]
    assert needs_indexed_documents(history, history[-1]["content"], None)
    assert not needs_indexed_documents(history, "换个话题，为什么天空是蓝色的？", None)
    assert indexed_scope(True, ["a", "b"], {"sourceIds": ["b", "c"]}) == (True, ["b"])
    assert turn_attachment_ids(["past"], ["new"], "解释公式") == ["new"]
    assert turn_attachment_ids(["past"], [], "只看刚上传的 PDF") == ["past"]
    assert turn_attachment_ids(["past"], [], "我的文档里有 PCA 吗？") == []
    assert is_plain_chat("帮我根据我的实验记录总结一下 PCA 的计算步骤")
    assert not is_plain_chat("把我的实验记录交给专家团队研读")
