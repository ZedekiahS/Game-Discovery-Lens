"""Optional local cross-encoder. Only the explicit install command may download files."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import logging
from pathlib import Path
from threading import Lock

import numpy as np

from app.services.embeddings import Weights

MODEL = Weights("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "1427fd652930e4ba29e8149678df786c240d8825",
                "onnx/model_quint8_avx2.onnx")
FILES = {MODEL.file: "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
         "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626"}
LIMIT = 20
logger = logging.getLogger(__name__)


class Reranker:
    def __init__(self, directory: str, *, download: bool = False):
        from huggingface_hub import snapshot_download
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        folder = Path(snapshot_download(MODEL.repository, revision=MODEL.revision, cache_dir=directory,
                                        local_files_only=not download, allow_patterns=list(FILES)))
        for name, expected in FILES.items():
            with (folder / name).open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                    raise ValueError(f"Reranker checksum mismatch for {name}")
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(320)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = SessionOptions()
        options.intra_op_num_threads = 4
        self.session = InferenceSession(str(folder / MODEL.file), options, providers=["CPUExecutionProvider"])
        self.lock = Lock()

    def score(self, query: str, texts: list[str]) -> np.ndarray:
        # Small length-sorted batches limit padding, memory and contention with the local LLM.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        scores = np.empty(len(texts), dtype=np.float32)
        with self.lock:
            for start in range(0, len(order), 5):
                batch = order[start:start + 5]
                encoded = self.tokenizer.encode_batch([(query, texts[i]) for i in batch])
                inputs = {"input_ids": np.array([item.ids for item in encoded], dtype=np.int64),
                          "attention_mask": np.array([item.attention_mask for item in encoded], dtype=np.int64)}
                scores[batch] = self.session.run(["logits"], inputs)[0][:, 0]
        if not np.isfinite(scores).all():
            raise ValueError("Non-finite reranker logits")
        return scores


@lru_cache(maxsize=2)
def local(directory: str) -> Reranker | None:
    try:
        return Reranker(directory)
    except Exception as exc:
        # Hub and ONNX Runtime use different exceptions for missing and damaged snapshots.
        logger.warning("Local reranker unavailable, using hybrid retrieval: %s", exc)
        return None


if __name__ == "__main__":
    from app.config import get_settings

    ranker = Reranker(get_settings().model_dir, download=True)
    print(MODEL.repository, MODEL.revision, ranker.score("How do I fish?", ["Equip a fishing rod."]).tolist())
