import importlib
import json

import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.mark.parametrize("name,text,params", [
    ("web_search", "PCA 最新研究", {"query": "PCA 最新研究"}),
    ("web_search", "https://example.org/pca", {"url": "https://example.org/pca"}),
    ("arxiv_reader", "attention mechanism", {"query": "attention mechanism"}),
    ("arxiv_reader", "1706.03762v2", {"arxiv_id": "1706.03762v2"}),
    ("arxiv_reader", "https://arxiv.org/abs/1706.03762", {"arxiv_id": "https://arxiv.org/abs/1706.03762"}),
])
@pytest.mark.parametrize('use_package_name', [True, False], ids=['package-name', 'tool-id'])
def test_skill_tag_maps_input_and_keeps_body_readable(name, text, params, use_package_name, app_client, monkeypatch):
    chat = importlib.import_module('backend.server.routers.chat')
    calls = []
    monkeypatch.setattr(chat, 'execute_tool', lambda name, arguments, **kwargs:
                        calls.append((name, arguments)) or {'success': True, 'results': []})
    monkeypatch.setattr(chat.llm_client, 'stream_llm', lambda *args, **kwargs: iter(['结果']))
    response = app_client.post('/api/chat/completions', headers={'X-Space-Key': 'tag-test'}, json={
        'messages': [{'role': 'user', 'content': text}],
        'skill': {'name': name.replace('_', '-') if use_package_name else name}, 'rag_enabled': True,
    })
    assert response.status_code == 200
    assert calls == [(name, params)]
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: {')]
    assert events[0]['type'] == 'tool_start'


def test_skill_tag_rejects_empty_queries_and_scope_bypass(app_client, monkeypatch):
    chat = importlib.import_module('backend.server.routers.chat')
    monkeypatch.setattr(chat, 'execute_tool', lambda *args, **kwargs: pytest.fail('must not execute'))
    monkeypatch.setattr(chat.llm_client, 'stream_llm', lambda *args, **kwargs: pytest.fail('must not summarize'))
    payload = {'message': '', 'skill': {'name': 'web_search'}}
    headers = {'X-Space-Key': 'tag-test'}
    assert app_client.post('/api/chat/completions', headers=headers, json=payload).status_code == 400
    payload.update(message='执行代码', skill={'name': 'run_python'}, rag_enabled=True)
    response = app_client.post('/api/chat/completions', headers=headers, json=payload)
    assert response.status_code == 200
    assert '/teams' in response.text
