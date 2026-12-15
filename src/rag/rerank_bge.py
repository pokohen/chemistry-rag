"""Local reranking with BAAI/bge-reranker-v2-m3 (a multilingual cross-encoder).

It scores each (question, passage) pair on its own, so unlike the Claude rerank it
costs nothing per question and gives the same order for the same input; passages
longer than the model's 512-token window are cut.
"""
from dataclasses import replace

from rag.retrieve import Hit

MODEL = "BAAI/bge-reranker-v2-m3"


class BgeReranker:
    def __init__(self, model: str = MODEL, device: str | None = None, max_length: int = 512):
        self.model, self.device, self.max_length = model, device, max_length
        self.encoder = None

    def _load(self):
        if self.encoder is None:
            import torch
            from sentence_transformers import CrossEncoder

            device = self.device or ("mps" if torch.backends.mps.is_available() else "cpu")
            self.encoder = CrossEncoder(self.model, device=device, max_length=self.max_length)
        return self.encoder

    def scores(self, query: str, hits: list[Hit]) -> list[float]:
        if not hits:
            return []
        pairs = [(query, hit.text) for hit in hits]
        return [float(score) for score in self._load().predict(pairs, batch_size=8)]

    def rerank(self, query: str, hits: list[Hit]) -> list[Hit]:
        """Hits by descending score (ties keep the RRF order), with rerank_rank set."""
        scored = sorted(zip(self.scores(query, hits), range(len(hits))), key=lambda pair: (-pair[0], pair[1]))
        return [replace(hits[i], rerank_score=None, rerank_rank=rank) for rank, (_, i) in enumerate(scored, 1)]
