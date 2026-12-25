"""Sentence embeddings that run locally on the CPU: no key, no cost per question.

The model is downloaded only by scripts that ask for it, never while serving a request. When it
is not on disk, `local_embedder` returns None and callers fall back to keyword search.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import threading
from typing import Protocol

import numpy as np

# Chinese questions must find English announcements and reviews, so the model has to be multilingual.
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DIMENSIONS = 384
MAX_TOKENS = 128
PADDING = "<pad>"
BATCH = 64
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Weights:
    """One ONNX export of the model, pinned so that stored vectors stay comparable."""

    repository: str
    revision: str
    file: str


STANDARD = Weights("Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q", "faf4aa4225822f3bc6376869cb1164e8e3feedd0",
                   "model_optimized.onnx")
# 8-bit weights for embedding a million sentences: 2.5 times as fast, and on average 0.995 similar to STANDARD.
COMPACT = Weights("Xenova/paraphrase-multilingual-MiniLM-L12-v2", "2c4055b12046f11709e9df2c122e59ffbdc2f900",
                  "onnx/model_quantized.onnx")


class Embedder(Protocol):
    name: str

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """One L2-normalised float32 row per text, so a dot product is the cosine similarity."""
        ...


def normalise(vectors: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return (vectors / np.maximum(lengths, 1e-12)).astype(np.float32)


class LocalEmbedder:
    name = MODEL_NAME

    def __init__(self, model_dir: str, *, download: bool = False, weights: Weights = STANDARD, threads: int = 0) -> None:
        """With threads=0, onnxruntime uses one thread per core."""
        # Imported here, so that starting the API without a model does not load them.
        from huggingface_hub import snapshot_download
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        files = Path(snapshot_download(
            weights.repository, revision=weights.revision, cache_dir=model_dir, local_files_only=not download,
            allow_patterns=[weights.file, "tokenizer.json"],
        ))
        self._tokenizer = Tokenizer.from_file(str(files / "tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding(
            pad_id=self._tokenizer.token_to_id(PADDING), pad_token=PADDING,
        )
        options = SessionOptions()
        options.intra_op_num_threads = threads
        self._session = InferenceSession(str(files / weights.file), options, providers=["CPUExecutionProvider"])
        self._inputs = {node.name for node in self._session.get_inputs()}

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        # A batch is padded to its longest text, so texts of similar length go together.
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        vectors = np.empty((len(texts), DIMENSIONS), dtype=np.float32)
        for at in range(0, len(order), BATCH):
            batch = order[at : at + BATCH]
            vectors[batch] = self._encode([texts[index] for index in batch])
        return normalise(vectors)

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        encoded = self._tokenizer.encode_batch(list(texts))
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        words = self._session.run(None, {k: v for k, v in inputs.items() if k in self._inputs})[0]
        # The model was trained with the mean of its word vectors as the sentence vector.
        weights = mask[..., None].astype(np.float32)
        return (words * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1)


def review_embedder(model_dir: str) -> LocalEmbedder | None:
    """The weights the stored reviews were embedded with, on one thread.

    More threads answer a single question slightly sooner, but use four times the CPU for it.
    """
    return local_embedder(model_dir, weights=COMPACT, threads=1)


_lock = threading.Lock()
_loaded: dict[tuple[str, Weights, int], LocalEmbedder] = {}


def local_embedder(model_dir: str, *, weights: Weights = STANDARD, threads: int = 0) -> LocalEmbedder | None:
    """The downloaded model, loaded once per process, or None when it is not there."""
    key = (model_dir, weights, threads)
    with _lock:
        if key not in _loaded:
            if not os.path.isdir(model_dir):
                return None
            try:
                _loaded[key] = LocalEmbedder(model_dir, weights=weights, threads=threads)
            except Exception as error:  # a missing or partial download raises several types
                logger.warning("Embedding model unavailable: %s", error)
                return None
        return _loaded[key]
