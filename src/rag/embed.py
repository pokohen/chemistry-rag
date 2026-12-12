import hashlib
import math
from abc import ABC, abstractmethod


class Embedder(ABC):
    model: str
    dim = 1024

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return vectors in input order."""


class FakeEmbedder(Embedder):
    model = "fake"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            digest = hashlib.shake_256(text.encode("utf-8")).digest(self.dim)
            vector = [2 * byte - 255 for byte in digest]
            norm = math.sqrt(sum(value * value for value in vector))
            vectors.append([value / norm for value in vector])
        return vectors


class BgeM3Embedder(Embedder):
    def __init__(self, model: str = "BAAI/bge-m3"):
        self.model = model
        self.encoder = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.encoder is None:
            import torch
            from sentence_transformers import SentenceTransformer

            device = "mps" if torch.backends.mps.is_available() else "cpu"
            try:
                self.encoder = SentenceTransformer(self.model, device=device, local_files_only=True)
            except (OSError, TypeError):
                # An incomplete cache can omit a required module configuration.
                self.encoder = SentenceTransformer(self.model, device=device)
        return self.encoder.encode(texts, batch_size=16, normalize_embeddings=True).tolist()
