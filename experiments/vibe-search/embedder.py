"""all-MiniLM-L6-v2 on the CPU, from the ONNX build that Chroma publishes. English only."""

import hashlib
import tarfile
import urllib.request
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

MODEL_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
MODEL_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
MODEL_DIR = Path(__file__).parent / "model"


def ensure_model() -> Path:
    folder = MODEL_DIR / "onnx"
    if not (folder / "model.onnx").exists():
        MODEL_DIR.mkdir(exist_ok=True)
        archive = MODEL_DIR / "onnx.tar.gz"
        urllib.request.urlretrieve(MODEL_URL, archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != MODEL_SHA256:
            archive.unlink()
            raise RuntimeError("the downloaded model does not match its expected checksum")
        with tarfile.open(archive) as tar:
            tar.extractall(MODEL_DIR, filter="data")
        archive.unlink()
    return folder


class Embedder:
    def __init__(self) -> None:
        folder = ensure_model()
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding()
        self.session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])

    def encode(self, texts: list[str], batch: int = 64) -> np.ndarray:
        """Unit vectors, one row per text."""
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for start in range(0, len(order), batch):
            rows = order[start : start + batch]
            encoded = self.tokenizer.encode_batch([texts[row] for row in rows])
            ids = np.array([item.ids for item in encoded], dtype=np.int64)
            mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
            hidden = self.session.run(
                None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            )[0]
            weights = mask[..., None].astype(np.float32)
            pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
            vectors[rows] = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
        return vectors
