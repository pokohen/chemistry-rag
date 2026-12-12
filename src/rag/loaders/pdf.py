import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pymupdf


HEADING = re.compile(r"^(\d+\.\d+)(?:\s*[:：]\s*|\s+)(?=[^\W\d_])(.+)$")
SUMMARY = re.compile(r"^(?:chapter\s+(?:\d+\s+)?summary|(?:\d+\s*장[. ]*)?(?:핵심\s*)?(?:요약|정리))$", re.I)


def resolve_pdf_path(path: Path) -> Path:
    path = path.expanduser()
    if path.exists():
        return path

    for form in ("NFD", "NFC"):
        candidate = Path(unicodedata.normalize(form, str(path)))
        if candidate.exists():
            return candidate

    canonical_name = unicodedata.normalize("NFC", path.name)
    parents = [path.parent]
    parents.extend(Path(unicodedata.normalize(form, str(path.parent))) for form in ("NFC", "NFD"))
    for parent in dict.fromkeys(parents):
        if parent.is_dir():
            for candidate in parent.iterdir():
                if unicodedata.normalize("NFC", candidate.name) == canonical_name:
                    return candidate
    return path


@dataclass(frozen=True)
class Section:
    number: str
    title: str


@dataclass(frozen=True)
class Page:
    number: int
    text: str
    has_figures: bool


def section_heading(line: str) -> Section | None:
    match = HEADING.match(line)
    if match:
        return Section(match[1], line)
    if SUMMARY.fullmatch(line):
        return Section("summary", line)
    return None


def extract_pages(pdf: pymupdf.Document) -> list[Page]:
    return [
        Page(page.number + 1, page.get_text(sort=True), bool(page.get_image_info()))
        for page in pdf
    ]


def render_page(pdf: pymupdf.Document, number: int, path: Path, dpi: int) -> None:
    pdf[number - 1].get_pixmap(dpi=dpi, alpha=False).save(path)
