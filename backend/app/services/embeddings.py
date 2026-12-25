"""Sentence embeddings that run locally on the CPU: no key, no cost per question.

The model is downloaded only by scripts that ask for it, never while serving a request. When it
is not on disk, `local_embedder` returns None and callers fall back to keyword search.
"""
from __future__ import annotations

from collections.abc import Sequence
import logging
import os
import threading
from typing import Protocol

import numpy as np

# Chinese questions must find English announcements, so the model has to be multilingual.
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
logger = logging.getLogger(__name__)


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

    def __init__(self, model_dir: str, *, download: bool = False) -> None:
        from fastembed import TextEmbedding

        options = {} if download else {"local_files_only": True}
        self._model = TextEmbedding(MODEL_NAME, cache_dir=model_dir, **options)

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        return normalise(np.array(list(self._model.embed(list(texts), batch_size=64))))


_lock = threading.Lock()
_loaded: dict[str, LocalEmbedder] = {}


def local_embedder(model_dir: str) -> LocalEmbedder | None:
    """The downloaded model, loaded once per process, or None when it is not there."""
    with _lock:
        if model_dir not in _loaded:
            if not os.path.isdir(model_dir):
                return None
            try:
                _loaded[model_dir] = LocalEmbedder(model_dir)
            except Exception as error:  # a missing or partial download raises several types
                logger.warning("Embedding model unavailable, using keywords only: %s", error)
                return None
        return _loaded[model_dir]
