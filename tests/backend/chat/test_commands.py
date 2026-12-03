import importlib

import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]
HEADERS = {"X-Space-Key": "qa-commands"}


def names(response):
    assert response.status_code == 200, response.text
    return {command['name'] for command in response.json()['commands']}


def test_commands_follow_current_skills_and_chat_scope(app_client, monkeypatch):
    bridge = importlib.import_module('backend.server.skills_bridge')
    response = app_client.get('/api/chat/commands', headers=HEADERS)
    assert names(response) == {'web_search', 'arxiv_reader'}
    for command in response.json()['commands']:
        prefix = '/skill ' + command['name'].replace('_', '-')
        assert command['command'] == prefix
        assert command['template'].startswith(prefix + ' ')
        assert command['example'].startswith(prefix + ' ')
        assert 'query' in command['template']
        assert command['title'] and command['argumentHint'] and command['example']
        assert not {'path', 'timeout', 'handler', 'parameters'} & command.keys()
    monkeypatch.setattr(bridge, '_REGISTRY', {name: spec for name, spec in bridge._REGISTRY.items() if name != 'web_search'})
    assert names(app_client.get('/api/chat/commands', headers=HEADERS)) == {'arxiv_reader'}


def test_commands_follow_conversation_expert_and_space(app_client):
    cid = app_client.post('/api/conversations', headers=HEADERS, json={}).json()['conversation']['id']
    assert app_client.put(f'/api/conversations/{cid}/expert', headers=HEADERS,
                          json={'config': {'name': '论文专家', 'toolNames': ['arxiv_reader']}}).status_code == 200
    endpoint = f'/api/chat/commands?conversationId={cid}'
    assert names(app_client.get(endpoint, headers=HEADERS)) == {'arxiv_reader'}
    assert app_client.get(endpoint, headers={'X-Space-Key': 'other'}).status_code == 404
    assert app_client.put(f'/api/conversations/{cid}/expert', headers=HEADERS,
                          json={'config': {'name': '无工具专家', 'toolNames': []}}).status_code == 200
    assert names(app_client.get(endpoint, headers=HEADERS)) == set()
    assert app_client.get('/api/chat/commands?conversationId=missing', headers=HEADERS).status_code == 404
