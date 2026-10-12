"""验证慢嵌入不阻塞事件循环，以及本地冷启动计时的归属。"""
import asyncio
import threading

import pytest

from backend.server.rag import service, local_embed
from backend.server.llm import llm_client

pytestmark = [pytest.mark.fast, pytest.mark.core]


def test_slow_embedding_leaves_event_loop_responsive(monkeypatch):
    started = threading.Event()
    released = threading.Event()
    main_thread = threading.get_ident()

    def embed(texts, **kwargs):
        assert threading.get_ident() != main_thread
        started.set()
        assert released.wait(timeout=3)
        kwargs['diagnostics'].update(coldStart=True, modelLoadMs=100, inferenceMs=10)
        return [[1.0, 0.0]]

    monkeypatch.setattr(llm_client, 'embed_exact', embed)

    async def run():
        details = {}
        task = asyncio.create_task(service._embed_texts(['PCA'], spec={'provider': 'local', 'model': 'test'},
                                                        is_query=True, embedding_diagnostics=details))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            # 嵌入尚未结束，主事件循环已经能执行请求工作。
            assert not task.done()
        finally:
            released.set()
        assert await task == [[1.0, 0.0]]
        assert details['coldStart'] is True

    asyncio.run(run())


def test_local_load_and_inference_diagnostics(monkeypatch):
    class Engine:
        loaded = False
        device_name = 'cpu'

        def matches_model(self, *args):
            return self.loaded

        def load(self, *args, **kwargs):
            self.loaded = True
            return True

        def embed(self, *args, **kwargs):
            return [[1.0]]

    engine = Engine()
    monkeypatch.setattr(local_embed, 'get_local_embedder', lambda: engine)
    for expected_cold in [True, False]:
        details = {}
        assert llm_client.embed_exact(['PCA'], provider='local', model='test', diagnostics=details) == [[1.0]]
        assert details['coldStart'] is expected_cold
        assert details['modelLoadMs'] >= 0 and details['inferenceMs'] >= 0
        assert details['device'] == 'cpu' and details['workerPid'] > 0
