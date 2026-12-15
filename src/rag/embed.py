import hashlib
import math
from abc import ABC, abstractmethod
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class M3Vectors:
    """bge-m3's three outputs for one text (R10).

    dense:   normalized CLS vector (what chunks_vec stores)
    sparse:  token id -> weight (lexical matching)
    colbert: one normalized vector per token after CLS, float16, shape (tokens, 1024)
    """
    dense: list[float]
    sparse: dict[int, float]
    colbert: np.ndarray


class HeadsUnavailable(RuntimeError):
    """bge-m3's sparse/ColBERT head files could not be loaded; dense still works."""


class Embedder(ABC):
    model: str
    dim = 1024

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return vectors in input order."""

    def encode(self, texts: list[str]) -> list[M3Vectors] | None:
        """All three bge-m3 outputs, or None when the embedder has no such heads."""
        return None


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
    """bge-m3 with its dense, sparse and ColBERT heads from one forward pass.

    The dense output is the same CLS vector sentence-transformers produced
    (pooling "cls" + normalize), so existing chunks_vec rows stay valid.
    Single-text calls (queries) are cached so retrieval and rerank share a pass.
    """
    MAX_LENGTH = 8192  # sentence-transformers' limit for bge-m3: keeps chunks_vec compatible
    CACHE = 64
    CACHE_TOKENS = 512  # only short texts (queries) are cached: at most ~64 MiB of ColBERT rows

    def __init__(self, model: str = "BAAI/bge-m3", device: str | None = None):
        self.model = model
        self.device = device
        self.encoder = None
        self.cache: OrderedDict[str, M3Vectors] = OrderedDict()

    def _load(self):
        if self.encoder is None:
            import torch
            from huggingface_hub import hf_hub_download
            from transformers import AutoModel, AutoTokenizer

            device = self.device or ("mps" if torch.backends.mps.is_available() else "cpu")

            def load(loader, **kwargs):
                try:
                    return loader(self.model, local_files_only=True, **kwargs)
                except OSError:
                    return loader(self.model, **kwargs)

            tokenizer = load(AutoTokenizer.from_pretrained)
            backbone = load(AutoModel.from_pretrained).to(device).eval()
            heads: dict | None = {}
            try:  # optional: without them dense search still works, the m3 reranker falls back
                for name, size in (("colbert_linear", 1024), ("sparse_linear", 1)):
                    layer = torch.nn.Linear(backbone.config.hidden_size, size)
                    try:
                        path = hf_hub_download(self.model, f"{name}.pt", local_files_only=True)
                    except Exception:
                        path = hf_hub_download(self.model, f"{name}.pt")
                    layer.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
                    heads[name] = layer.to(device).eval()
            except Exception as exc:
                import logging
                logging.getLogger("rag.embed").warning("bge-m3 heads unavailable (%s): dense only", type(exc).__name__)
                heads = None
            skip = {tokenizer.cls_token_id, tokenizer.eos_token_id, tokenizer.pad_token_id, tokenizer.unk_token_id}
            self.encoder = (torch, device, tokenizer, backbone, heads, skip)
        return self.encoder

    def _forward(self, texts: list[str], batch: int = 8, heads_needed: bool = True) -> list[M3Vectors]:
        torch, device, tokenizer, backbone, heads, skip = self._load()
        if heads is None and heads_needed:
            raise HeadsUnavailable("bge-m3 sparse/ColBERT heads are not loaded.")
        out: list[M3Vectors | None] = [None] * len(texts)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))  # less padding
        with torch.inference_mode():
            for start in range(0, len(order), batch):
                ids = order[start:start + batch]
                enc = tokenizer([texts[i] for i in ids], padding=True, truncation=True,
                                max_length=self.MAX_LENGTH, return_tensors="pt").to(device)
                hidden = backbone(**enc).last_hidden_state
                dense = torch.nn.functional.normalize(hidden[:, 0], dim=-1).float().cpu()
                if heads is None:  # dense only
                    for row, i in enumerate(ids):
                        out[i] = M3Vectors(dense[row].tolist(), {}, np.zeros((0, 1024), dtype=np.float16))
                    continue
                weights = torch.relu(heads["sparse_linear"](hidden)).squeeze(-1)
                colbert = torch.nn.functional.normalize(heads["colbert_linear"](hidden[:, 1:]), dim=-1)
                weights, colbert = weights.float().cpu(), colbert.float().cpu()
                tokens, mask = enc["input_ids"].cpu(), enc["attention_mask"].cpu()
                for row, i in enumerate(ids):
                    length = int(mask[row].sum())
                    sparse: dict[int, float] = {}
                    for token, weight in zip(tokens[row, :length].tolist(), weights[row, :length].tolist()):
                        if token not in skip and weight > 0 and weight > sparse.get(token, 0.0):
                            sparse[token] = weight
                    out[i] = M3Vectors(dense[row].tolist(), sparse,
                                       colbert[row, :length - 1].numpy().astype(np.float16))
        return out  # type: ignore[return-value]

    def encode(self, texts: list[str]) -> list[M3Vectors]:
        if not texts:
            return []
        if len(texts) == 1 and texts[0] in self.cache:
            self.cache.move_to_end(texts[0])
            return [self.cache[texts[0]]]
        result = self._forward(texts)
        if len(texts) == 1 and len(result[0].colbert) <= self.CACHE_TOKENS:
            self.cache[texts[0]] = result[0]
            while len(self.cache) > self.CACHE:
                self.cache.popitem(last=False)
        return result

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return [vectors.dense for vectors in self.encode(texts)]
        except HeadsUnavailable:
            return [vectors.dense for vectors in self._forward(texts, heads_needed=False)]
