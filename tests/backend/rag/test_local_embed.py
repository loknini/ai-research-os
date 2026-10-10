from __future__ import annotations

from types import SimpleNamespace
import json
import pytest
from backend.server.rag import local_embed, service
from backend.server.core import config


@pytest.mark.parametrize("name, pooling", [
    ("BAAI/bge-small-en-v1.5", "cls"), ("BAAI_bge-small-en-v1.5", "cls"),
    ("BAAI/bge-small-zh-v1.5", "cls"), ("BAAI/bge-m3", "last_token"),
    ("BAAI/bge-en-icl", "last_token"), ("Qwen/Qwen3-Embedding-0.6B", "last_token")])
def test_model_recipe_detection_stays_lazy(monkeypatch, name, pooling):
    monkeypatch.setattr(local_embed, "probe_local_model", lambda *args: {"resolvable": False})
    monkeypatch.setattr(local_embed, "_ensure_imports", lambda: pytest.fail("must stay lazy"))
    assert local_embed.local_embedding_options(name)["pooling"] == pooling


def test_renamed_snapshot_uses_original_model_identity(monkeypatch, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({
        "_name_or_path": "/cache/BAAI/bge-small-en/"}), encoding="utf-8")
    monkeypatch.setattr(local_embed, "probe_local_model",
                        lambda *args: {"resolvable": True, "path": str(tmp_path)})
    assert local_embed.local_embedding_options("renamed")["pooling"] == "cls"


def test_corrected_bge_profile_rejects_old_vectors(monkeypatch):
    settings = {"embedProvider": "local", "embedLocalModel": "BAAI_bge-small-en-v1.5",
                "embedLocalRevision": "commit",
                "embedQueryInstruction": local_embed._QWEN_QUERY_INSTRUCTION}
    monkeypatch.setattr(config, "get_effective_llm_settings", lambda: settings)
    monkeypatch.setattr(local_embed, "probe_local_model", lambda *args: {"resolvable": False})
    spec = service._current_embedding_spec()
    assert spec["revision"] == "commit:pipeline:bge-cls-v1"
    assert spec["load_revision"] == "commit"
    assert spec["query_instruction"] == local_embed._BGE_QUERY_INSTRUCTION
    old = {**spec, "revision": "commit"}
    assert not service._embedding_profile_matches_spec(old, spec)
    assert service._embedding_profile(old, 384)["id"] != service._embedding_profile(spec, 384)["id"]
    settings["embedQueryInstruction"] = "Custom retrieval instruction:"
    assert service._current_embedding_spec()["query_instruction"] == settings["embedQueryInstruction"]
    settings["embedLocalModel"] = "Qwen_Qwen3-Embedding-0.6B"
    assert service._current_embedding_spec()["revision"] == "commit"


@pytest.fixture
def fake_engine(monkeypatch):
    torch = pytest.importorskip("torch")
    calls = []
    class Batch(dict):
        def to(self, device): return self
    class Tokenizer:
        eos_token = "<eos>"
        def __call__(self, texts, **kwargs):
            calls.append((texts, kwargs))
            return Batch(attention_mask=torch.tensor([[1, 1, 0]] * len(texts)))
    class Model:
        def __call__(self, **batch):
            n = batch["attention_mask"].shape[0]
            return SimpleNamespace(last_hidden_state=torch.tensor(
                [[[3., 4.], [0., 2.], [1., 0.]]] * n))
    monkeypatch.setattr(local_embed, "_ensure_imports", lambda: None)
    monkeypatch.setattr(local_embed, "_torch", torch)
    engine = local_embed.LocalEmbedder()
    engine._model, engine._tokenizer = Model(), Tokenizer()
    engine._device = torch.device("cpu")
    return engine, calls


def test_bge_cls_pooling_query_only_prefix_and_length_limit(fake_engine):
    engine, calls = fake_engine
    engine._options = local_embed.local_embedding_options("BAAI/bge-small-en-v1.5")
    assert engine.embed(["passage"], instruction="ignored")[0] == pytest.approx([.6, .8])
    assert calls[-1][0] == ["passage"]
    assert calls[-1][1]["max_length"] == 512
    engine.embed(["question"], is_query=True, instruction=local_embed._QWEN_QUERY_INSTRUCTION,
                 max_length=8192)
    assert calls[-1][0] == [local_embed._BGE_QUERY_INSTRUCTION + " question"]
    assert calls[-1][1]["max_length"] == 512
    assert "<eos>" not in calls[-1][0][0]


def test_qwen_pooling_prompt_and_explicit_length_remain_compatible(fake_engine):
    engine, calls = fake_engine
    assert engine.embed(["question"], is_query=True, instruction="task")[0] == pytest.approx([0., 1.])
    assert calls[-1][0] == ["Instruct: task\nQuery: question<eos>"]
    assert calls[-1][1]["max_length"] == 8192
    engine.embed(["long"], max_length=32768)
    assert calls[-1][1]["max_length"] == 32768


def test_bge_loader_uses_right_padding_and_truncation(monkeypatch, tmp_path):
    calls = {}
    fake_torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False),
                                 device=lambda name: SimpleNamespace(type=name))
    class Model:
        config = SimpleNamespace(hidden_size=384)
        def to(self, device): return self
        def eval(self): pass
    def tokenize(path, **kwargs):
        calls.update(kwargs)
        return object()
    monkeypatch.setattr(local_embed, "_ensure_imports", lambda: None)
    monkeypatch.setattr(local_embed, "_torch", fake_torch)
    monkeypatch.setattr(local_embed, "_transformers", SimpleNamespace(
        AutoTokenizer=SimpleNamespace(from_pretrained=tokenize),
        AutoModel=SimpleNamespace(from_pretrained=lambda *a, **kw: Model())))
    engine = local_embed.LocalEmbedder()
    monkeypatch.setattr(engine, "_resolve_model_path", lambda *args: tmp_path)
    monkeypatch.setattr(local_embed, "local_embedding_options", lambda *args: {
        "pooling": "cls", "max_length": 512, "query_instruction": "", "pipeline_revision": "test"})
    assert engine.load("bge")
    assert calls["padding_side"] == calls["truncation_side"] == "right"
    assert engine.dims == 384
