import importlib
import json

import pymupdf
import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]


def pdf_bytes(pages):
    with pymupdf.open() as document:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_text((72, 100), text)
        return document.tobytes()


def conversation(client, key, name='new'):
    response = client.post('/api/conversations', headers={'X-Space-Key': key}, json={'title': name})
    assert response.status_code == 200
    return response.json()['conversation']['id']


def upload(client, key, conversation_id, content, name='research.pdf'):
    return client.post(f'/api/chat/conversations/{conversation_id}/attachments',
                       headers={'X-Space-Key': key}, files={'file': (name, content, 'application/pdf')})


def test_pdf_context_citations_scope_persistence_and_cleanup(app_client, monkeypatch, isolated_runtime):
    chat = importlib.import_module('backend.server.routers.chat')
    monkeypatch.setattr(chat.rag_service, 'retrieve_details', lambda *a, **kw: pytest.fail('no global retrieval'))
    prompts = []
    monkeypatch.setattr(chat.llm_client, 'stream_llm', lambda messages, **kw: prompts.append(messages) or iter(['PCA explanation [1].']))
    first = conversation(app_client, 'pdf-test')
    second = conversation(app_client, 'pdf-test')
    response = upload(app_client, 'pdf-test', first, pdf_bytes(['PCA covariance eigenvectors preserve variance.', 'Projection uses the principal components.']))
    assert response.status_code == 200, response.text
    attachment = response.json()['attachment']
    assert attachment['pageCount'] == 2
    endpoint = f'/api/chat/conversations/{first}/attachments/{attachment["id"]}/file'
    assert app_client.get(endpoint, headers={'X-Space-Key': 'pdf-test'}).content.startswith(b'%PDF-')
    assert app_client.get(endpoint, headers={'X-Space-Key': 'other-space'}).status_code == 404
    payload = {'conversationId': first, 'attachment_ids': [attachment['id']], 'rag_enabled': True,
               'messages': [{'role': 'user', 'content': 'How does PCA work?'}]}
    response = app_client.post('/api/chat/completions', headers={'X-Space-Key': 'pdf-test'}, json=payload)
    assert response.status_code == 200
    assert 'covariance' in prompts[-1][0]['content']
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: {')]
    sources = next(event['sources'] for event in events if event['type'] == 'rag_sources')
    assert sources and sources[0]['attachmentId'] == attachment['id']
    assert sources[0]['pageStart'] == 1 and sources[0]['provenance']['sourceSpans'][0]['bbox']
    payload['conversationId'] = second
    assert app_client.post('/api/chat/completions', headers={'X-Space-Key': 'pdf-test'}, json=payload).status_code == 404
    # A persisted user message protects the original PDF from a stale draft deletion.
    response = app_client.post(f'/api/conversations/{first}/messages', headers={'X-Space-Key': 'pdf-test'},
                              json={'role': 'user', 'content': 'PCA?', 'metadata': {'attachments': [attachment]}})
    assert response.status_code == 200, response.text
    assert app_client.delete(endpoint[:-5], headers={'X-Space-Key': 'pdf-test'}).status_code == 409
    payload['conversationId'] = first
    payload['messages'].append({'role': 'user', 'content': 'Explain that formula further.'})
    response = app_client.post('/api/chat/completions', headers={'X-Space-Key': 'pdf-test'}, json=payload)
    assert 'covariance' in prompts[-1][0]['content']
    assert app_client.delete(f'/api/conversations/{first}', headers={'X-Space-Key': 'pdf-test'}).json()['success']
    assert not list(isolated_runtime.data_dir.glob('chat-attachments/**/*.pdf'))
    assert app_client.get(endpoint, headers={'X-Space-Key': 'pdf-test'}).status_code == 404


def test_pdf_validation_and_unused_attachment_removal(app_client, monkeypatch, isolated_runtime):
    service = importlib.import_module('backend.server.services.chat_attachments')
    cid = conversation(app_client, 'pdf-validation')
    assert upload(app_client, 'wrong-space', cid, pdf_bytes(['test'])).status_code == 404
    assert upload(app_client, 'pdf-validation', cid, b'not a pdf').status_code == 422
    assert upload(app_client, 'pdf-validation', cid, b'plain text', 'a.txt').status_code == 415
    assert upload(app_client, 'pdf-validation', cid, pdf_bytes([''])).status_code == 422
    monkeypatch.setattr(service, 'MAX_PAGES', 1)
    assert upload(app_client, 'pdf-validation', cid, pdf_bytes(['one', 'two'])).status_code == 422
    monkeypatch.setattr(service, 'MAX_FILE_BYTES', 10)
    assert upload(app_client, 'pdf-validation', cid, pdf_bytes(['one'])).status_code == 413
    assert not list(isolated_runtime.data_dir.glob('chat-attachments/**/*.*'))
    monkeypatch.setattr(service, 'MAX_FILE_BYTES', 1024 * 1024)
    response = upload(app_client, 'pdf-validation', cid, pdf_bytes(['PCA context']))
    attachment = response.json()['attachment']
    endpoint = f'/api/chat/conversations/{cid}/attachments/{attachment["id"]}'
    # Legacy/free-form metadata must not make an unrelated draft undeletable.
    assert app_client.post(f'/api/conversations/{cid}/messages', headers={'X-Space-Key': 'pdf-validation'},
                           json={'role': 'user', 'content': 'earlier message',
                                 'metadata': {'attachments': ['legacy-value', 42]}}).status_code == 200
    assert app_client.delete(endpoint, headers={'X-Space-Key': 'pdf-validation'}).status_code == 200
    assert not list(isolated_runtime.data_dir.glob('chat-attachments/**/*.*'))


def test_long_pdf_selection_uses_query_context_neighbors_and_budget(tmp_path, monkeypatch):
    service = importlib.import_module('backend.server.services.chat_attachments')
    path = tmp_path / 'parsed.json'
    chunks = [{'content': ('ordinary unrelated document text ' * 20), 'page_start': i + 1, 'page_end': i + 1} for i in range(60)]
    chunks[40]['content'] = 'PCA eigenvalues explain the covariance formula. ' * 12
    path.write_text(json.dumps(chunks), encoding='utf-8')
    monkeypatch.setattr(service, 'attachment_path', lambda *args: path)
    monkeypatch.setattr(service, 'CONTEXT_CHAR_BUDGET', 2400)
    block, sources = service.attachment_evidence([{'id': 'one', 'fileName': 'book.pdf'}], 's', 'c',
                                               'Explain that formula.', 'PCA covariance eigenvalues', 1)
    assert any(source['pageStart'] == 41 for source in sources)
    assert any(source['pageStart'] in (40, 42) for source in sources)
    assert sum(len(source['snippet']) for source in sources) <= 2400
    assert '局部片段' in block
    _, overview = service.attachment_evidence([{'id': 'one', 'fileName': 'book.pdf'}], 's', 'c', 'Summarize this PDF', '', 1)
    assert overview[0]['pageStart'] == 1 and overview[-1]['pageStart'] == 60
