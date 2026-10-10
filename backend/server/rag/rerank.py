"""Optional local Cross-Encoder. No downloads and no new mandatory dependencies."""
from __future__ import annotations

import math
import threading
from pathlib import Path

_lock = threading.Lock()
_model = None
_tokenizer = None
_model_path = ""


def score_pairs(question: str, passages: list[str], model_path: str) -> list[float]:
    global _model, _tokenizer, _model_path
    path = Path(model_path).expanduser()
    if not model_path or not path.is_dir():
        raise ValueError("本地精排模型目录不存在；请配置已下载的 Cross-Encoder")
    with _lock:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        resolved = str(path.resolve())
        if _model is None or _model_path != resolved:
            tokenizer = AutoTokenizer.from_pretrained(
                resolved, local_files_only=True, trust_remote_code=False)
            model, loading = AutoModelForSequenceClassification.from_pretrained(
                resolved, local_files_only=True, trust_remote_code=False,
                use_safetensors=True, output_loading_info=True)
            if loading.get("missing_keys") or loading.get("mismatched_keys"):
                raise ValueError("模型缺少已训练的分类权重，不能用于精排")
            if model.config.num_labels not in (1, 2):
                raise ValueError("需要单分数或二分类 Cross-Encoder 模型")
            model.eval()
            _model, _tokenizer, _model_path = model, tokenizer, resolved
        result = []
        for start in range(0, len(passages), 4):
            batch = passages[start:start + 4]
            encoded = _tokenizer([question] * len(batch), batch, padding=True,
                                 truncation=True, max_length=512, return_tensors="pt")
            with torch.no_grad():
                logits = _model(**encoded).logits.float()
                scores = (torch.sigmoid(logits[:, 0]) if logits.shape[-1] == 1
                          else torch.softmax(logits, dim=-1)[:, 1])
            result.extend(float(value) for value in scores.tolist())
        if len(result) != len(passages) or any(not math.isfinite(x) for x in result):
            raise ValueError("精排模型返回无效分数")
        return result
