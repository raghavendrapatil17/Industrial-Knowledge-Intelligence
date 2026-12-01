"""
Optional dense (semantic) embeddings via sentence-transformers.

Left out of the offline agent-skill package: it downloads a model on first use, so the
skill ships BM25 + knowledge-graph retrieval only. `backend.vectorstore` imports this
module lazily and silently skips it when it is absent.
"""
from __future__ import annotations

import os

ENABLED = os.getenv("USE_DENSE_EMBEDDINGS", "0") == "1"


class DenseIndex:
    def __init__(self, texts: list[str]):
        import numpy as np
        from sentence_transformers import SentenceTransformer
        self._np = np
        self._model = SentenceTransformer("all-MiniLM-L6-v2")
        self._emb = np.asarray(self._model.encode(texts, normalize_embeddings=True),
                               dtype="float32")

    def scores(self, query: str) -> list[float]:
        qv = self._model.encode([query], normalize_embeddings=True)[0]
        return [float(x) for x in self._emb @ self._np.asarray(qv, dtype="float32")]
