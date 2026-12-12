import bisect
import re
from dataclasses import dataclass

from rag.loaders.pdf import Page, Section, section_heading


TOKEN = re.compile(r"[가-힣]|[^\W가-힣]{1,5}|[^\s]")
PARAGRAPH_END = re.compile(r"\n\n+")


@dataclass(frozen=True)
class Chunk:
    text: str
    locator: dict
    token_count: int


def estimate_tokens(text: str) -> int:
    return sum(1 for _ in TOKEN.finditer(text))


def _section_chunks(
    section: Section,
    parts: list[tuple[int, str]],
    size: int,
    overlap: float,
) -> list[Chunk]:
    if not parts:
        return []
    prefix = f"[{section.title}]\n"
    prefix_tokens = estimate_tokens(prefix)
    budget = size - prefix_tokens
    if budget < 1:
        raise ValueError(f"Chunk size is too small for section title {section.title!r}.")
    shared = round(budget * overlap)
    pages = []
    offsets = []
    offset = 0
    for page, text in parts:
        offsets.append(offset)
        pages.append(page)
        offset += len(text) + 2
    content = "\n\n".join(text for _, text in parts)
    tokens = list(TOKEN.finditer(content))
    starts = [token.start() for token in tokens]
    breaks = [bisect.bisect_left(starts, match.end()) for match in PARAGRAPH_END.finditer(content)]

    chunks = []
    start = 0
    while start < len(tokens):
        stop = min(start + budget, len(tokens))
        if stop < len(tokens):
            boundary = bisect.bisect_right(breaks, stop) - 1
            if boundary >= 0 and breaks[boundary] - start >= max(shared + 1, budget * 0.75):
                stop = breaks[boundary]
        first_offset, last_offset = starts[start], tokens[stop - 1].end()
        first = pages[bisect.bisect_right(offsets, first_offset) - 1]
        last = pages[bisect.bisect_right(offsets, last_offset - 1) - 1]
        locator = {"page": first, "section": section.number}
        if first != last:
            locator["pages"] = [first, last]
        chunks.append(Chunk(prefix + content[first_offset:last_offset], locator, prefix_tokens + stop - start))
        if stop == len(tokens):
            break
        start = max(start + 1, stop - shared)
    return chunks


def chunk_pages(
    pages: list[Page],
    size: int,
    overlap: float,
    page_sections: dict[int, Section] | None = None,
) -> list[Chunk]:
    if size <= 0 or not 0 <= overlap < 1:
        raise ValueError("Chunk size must be positive and overlap must be in [0, 1).")
    sections = page_sections or {}
    section = Section("", "Document")
    parts: list[tuple[int, str]] = []
    chunks = []
    for page in pages:
        if page.number in sections and sections[page.number] != section:
            chunks.extend(_section_chunks(section, parts, size, overlap))
            parts = []
            section = sections[page.number]
        for paragraph in page.text.split("\n\n"):
            heading = section_heading(paragraph)
            # An explicit page map defines the boundaries for that edition.
            if heading and not sections:
                if heading.number != section.number:
                    chunks.extend(_section_chunks(section, parts, size, overlap))
                    parts = []
                section = heading
            elif paragraph.strip():
                parts.append((page.number, paragraph.strip()))
    chunks.extend(_section_chunks(section, parts, size, overlap))
    return chunks
