import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Config:
    chunk_size: int
    chunk_overlap: float
    render_dpi: int
    embed_model: str
    embed_dim: int
    db_path: Path
    data_dir: Path
    section_maps: dict[str, dict[int, tuple[str, str]]] = field(default_factory=dict)

    bm25_k: int = 20
    vec_k: int = 20
    final_k: int = 6
    retrieval_mode: str = "basic"  # basic | translate | rerank (R4)
    rerank_candidates: int = 30
    rerank_excerpt_tokens: int = 350  # text per candidate sent to the reranker
    reranker: str = "sonnet"  # sonnet | m3 | m3_sonnet (R10)
    m3_keep: int = 10  # m3_sonnet: candidates bge-m3 passes on to Sonnet
    image_mode: str = "auto"
    image_pages: int = 3
    verify: str = "on"
    duplicate_threshold: float = 0.92
    max_retries: int = 1  # answer again when the evaluation finds problems (0 = never)
    daily_budget_usd: float = 10.0  # stop answering once today's logged cost reaches this (0 = no limit)

    @classmethod
    def load(cls, path: Path = Path("config.yaml")) -> "Config":
        values = yaml.safe_load(path.read_text(encoding="utf-8"))
        values["db_path"] = path.parent / values["db_path"]
        legacy_translate = values.pop("query_translate", None)
        if legacy_translate in (True, "on") and "retrieval_mode" not in values:
            values["retrieval_mode"] = "translate"  # the old keyword translation became a mode
        if values.get("retrieval_mode", "basic") not in {"basic", "translate", "rerank"}:
            raise ValueError("retrieval_mode must be basic, translate or rerank.")
        if not 1 <= int(values.get("final_k", 6)) <= 20:
            raise ValueError("final_k must be between 1 and 20.")
        retries = values.get("max_retries", 1)
        if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 2:
            raise ValueError("max_retries must be a whole number from 0 to 2.")
        try:
            budget = float(values.get("daily_budget_usd", 10.0))
        except (TypeError, ValueError):
            raise ValueError("daily_budget_usd must be a number.") from None
        if not math.isfinite(budget) or budget < 0:
            raise ValueError("daily_budget_usd must be 0 (no limit) or a positive number.")
        values["daily_budget_usd"] = budget
        if values.get("reranker", "sonnet") not in {"sonnet", "m3", "m3_sonnet"}:
            raise ValueError("reranker must be sonnet, m3 or m3_sonnet.")
        keep = values.get("m3_keep", 10)
        if isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= 60:
            raise ValueError("m3_keep must be an integer between 1 and 60.")
        if not 1 <= int(values.get("rerank_candidates", 30)) <= 60:
            raise ValueError("rerank_candidates must be between 1 and 60 (the reranked pool size).")
        for name in ("images", "verify"):
            if name in values and isinstance(values[name], bool):
                values[name] = "on" if values[name] else "off"
            if name in values and values[name] not in {"on", "off"}:
                raise ValueError(f"{name} must be on or off.")
        legacy = values.pop("images", "on")
        values.setdefault("image_mode", {"on": "auto", "off": "off"}[legacy])
        if values["image_mode"] is False:  # PyYAML treats unquoted "off" as a boolean.
            values["image_mode"] = "off"
        if values["image_mode"] not in {"off", "auto", "tool"}:
            raise ValueError("image_mode must be off, auto or tool.")
        return cls(**values, data_dir=path.parent / "data")
