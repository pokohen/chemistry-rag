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
    query_translate: str = "off"
    image_mode: str = "auto"
    image_pages: int = 3
    verify: str = "on"
    duplicate_threshold: float = 0.92

    @classmethod
    def load(cls, path: Path = Path("config.yaml")) -> "Config":
        values = yaml.safe_load(path.read_text(encoding="utf-8"))
        values["db_path"] = path.parent / values["db_path"]
        for name in ("query_translate", "images", "verify"):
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
