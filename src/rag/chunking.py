import bisect
import re
from dataclasses import dataclass

from rag.loaders.pdf import Page, Section, section_heading, section_number_key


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
    contents = set() if sections else _contents_runs(pages)
    following = {} if sections else _following_headings(pages, contents)
    for page in pages:
        if page.number in sections and sections[page.number] != section:
            chunks.extend(_section_chunks(section, parts, size, overlap))
            parts = []
            section = sections[page.number]
        for index, paragraph in enumerate(page.text.split("\n\n")):
            if (page.number, index) in contents:
                continue  # a table of contents, not content
            heading = section_heading(paragraph)
            # Section numbers only move forward; a smaller number is a table
            # row, a cross-reference or a list item, so keep it as text. A
            # heading in another chapter that is soon followed by the next
            # section of the current chapter ("24.7" between 5.1 and 5.2) is a
            # cross-reference too; a real chapter change is not interrupted.
            if heading and section.number and heading.number != section.number:
                new, old = section_number_key(heading.number), section_number_key(section.number)
                if new is None or (old is not None and new < old):
                    heading = None
                elif old is not None and new[0] != old[0] and any(
                        k[0] == old[0] for k in following.get((page.number, index), [])):
                    heading = None
            # An explicit page map defines the boundaries for that edition.
            if heading and not sections:
                if heading.number != section.number:
                    chunks.extend(_section_chunks(section, parts, size, overlap))
                    parts = []
                section = heading
            elif paragraph.strip():
                parts.append((page.number, paragraph.strip()))
    chunks.extend(_section_chunks(section, parts, size, overlap))
    return _merge_small(chunks, size, min(MIN_TOKENS, size // 4))


MIN_TOKENS = 120
CONTENTS_RUN = 3
LOOKAHEAD = 3


def _following_headings(pages: list[Page], contents: set[tuple[int, int]]) -> dict[tuple[int, int], list[tuple[int, ...]]]:
    """For each heading position, the section numbers of the next few headings."""
    found: list[tuple[tuple[int, int], tuple[int, ...]]] = []
    for page in pages:
        for index, paragraph in enumerate(page.text.split("\n\n")):
            if (page.number, index) in contents:
                continue
            heading = section_heading(paragraph)
            key = section_number_key(heading.number) if heading else None
            if key is not None:
                found.append(((page.number, index), key))
    return {position: [k for _, k in found[i + 1:i + 1 + LOOKAHEAD]] for i, (position, _) in enumerate(found)}


def _contents_runs(pages: list[Page]) -> set[tuple[int, int]]:
    """Find tables of contents: three or more section headings in a row with no text between."""
    found: set[tuple[int, int]] = set()
    run: list[tuple[int, int]] = []
    for page in pages:
        for index, paragraph in enumerate(page.text.split("\n\n")):
            if not paragraph.strip():
                continue
            if section_heading(paragraph):
                run.append((page.number, index))
                continue
            if len(run) > CONTENTS_RUN:
                found.update(run[:-1])  # the last heading is the one this text belongs to
            run = []
    if len(run) >= CONTENTS_RUN:
        found.update(run)

    # A contents page whose long titles wrap onto a second line breaks the run
    # above. Also treat a heading as a contents entry when the same section
    # number appears again later and its page lists several headings.
    occurrences: list[tuple[tuple[int, int], str]] = []
    per_page: dict[int, int] = {}
    for page in pages:
        for index, paragraph in enumerate(page.text.split("\n\n")):
            heading = section_heading(paragraph)
            if heading:
                occurrences.append(((page.number, index), heading.number))
                per_page[page.number] = per_page.get(page.number, 0) + 1
    last_seen = {number: position for position, number in occurrences}
    for position, number in occurrences:
        if last_seen[number] != position and per_page[position[0]] >= CONTENTS_RUN:
            found.add(position)
    return found


def _merge_small(chunks: list[Chunk], size: int, minimum: int = MIN_TOKENS) -> list[Chunk]:
    """Fold a short chunk into the previous one of the same section.

    Section ends and heading-only stubs otherwise become tiny chunks that win
    search slots without carrying an answer.
    """
    merged: list[Chunk] = []
    for chunk in chunks:
        previous = merged[-1] if merged else None
        prefix, _, body = chunk.text.partition("\n")
        body_tokens = estimate_tokens(body)
        if body_tokens == 0:
            continue  # nothing but a title
        if (chunk.token_count < minimum and previous is not None
                and previous.locator.get("section") == chunk.locator.get("section")
                and previous.token_count + body_tokens <= size + minimum):
            first = previous.locator["page"]
            last = (chunk.locator.get("pages") or [chunk.locator["page"]] * 2)[1]
            locator = {"page": first, "section": previous.locator.get("section")}
            if last != first:
                locator["pages"] = [first, last]
            merged[-1] = Chunk(previous.text + "\n\n" + body, locator, previous.token_count + body_tokens)
        else:
            merged.append(chunk)
    return merged
