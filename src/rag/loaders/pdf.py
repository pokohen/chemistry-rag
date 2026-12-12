import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pymupdf


# "1.6 sp3 Hybrid…", "10.1: Aquatic Chemistry", "15-1. 방향족 화합물의 명명" → 1.6, 10.1, 15.1
HEADING = re.compile(r"^(\d{1,2})[.-](\d{1,2})(?:\s*[:：.]\s*|\s+)(.+)$")
# LibreTexts page footers such as "219 (10.1.1)": page 219, section 10.1.
FOOTER = re.compile(r"^\s*\d{1,4}\s+\((\d{1,2})\.(\d{1,2})(?:\.\d+)*\)\s*$", re.M)
# Other LibreTexts exports: "2.4.2   https://chem.libretexts.org/@go/page/474096" (section 2.4, page 2).
# Text extraction can glue the next words to the page id, so only the footer part is matched.
FOOTER_URL = re.compile(r"^[ \t]*(\d{1,2})\.(\d{1,2})\.\d{1,3}[ \t]+https?://(?:[a-z0-9-]+\.)?libretexts\.org/@go/page/(?:\d{6}|\d{5}(?!\d))", re.M)
# Chapter summary pages: "11.S.1   https://chem.libretexts.org/@go/page/…"
FOOTER_URL_EXTRA = re.compile(r"^[ \t]*\d{1,2}\.[A-Z]{1,3}\.\d{1,3}[ \t]+https?://(?:[a-z0-9-]+\.)?libretexts\.org/@go/page/(?:\d{6}|\d{5}(?!\d))", re.M)
TITLE_LINE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s*:\s*(\S.{1,120}?)\s*$", re.M)
# Pages that are about the book rather than the subject.
MATTER = {"index", "glossary", "detailed licensing", "licensing", "licensing overview", "table of contents"}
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


def _looks_like_title(title: str) -> bool:
    """Reject table rows such as "2.06 J g-1 K-1 ..." or "70.6 s 122 s 99.762%"."""
    title = title.strip()
    words = title.split()
    if not words or not 2 <= len(title) <= 100 or "%" in title:
        return False
    if re.search(r"\blicen[cs]ed?\b", title, re.I):
        return False  # a figure credit: "14.6: Carbocation Rearrangements by T. Soderberg is licensed …"
    first = words[0]
    # A single letter ("J g-1", "s 122") is a unit in a table row; "E2", "SN1"
    # and "sp3" are fine.
    if len(first) < 2 or not (first[0].isalpha() or re.fullmatch(r"\d{1,3}[A-Za-z]{1,2}", first)):
        return False  # "1H NMR" and "13C" are fine
    return sum(ch.isdigit() for ch in title) <= len(title) * 0.3


def section_heading(line: str) -> Section | None:
    match = HEADING.match(line)
    if match and int(match[1]) <= 40 and _looks_like_title(match[3]):
        return Section(f"{int(match[1])}.{int(match[2])}", line)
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


def section_number_key(number: str) -> tuple[int, ...] | None:
    try:
        return tuple(int(part) for part in number.split("."))
    except ValueError:
        return None


def is_book_matter(page: Page) -> bool:
    first = next((line.strip() for line in page.text.splitlines() if line.strip()), "")
    return first.casefold() in MATTER


def footer_sections(pages: list[Page]) -> dict[int, Section] | None:
    """Map pages to sections from LibreTexts-style footers, or None if the PDF has none.

    Pages before the first footer and after the last one (cover, contents,
    licensing lists, index) are left out of the map so they can be skipped.
    """
    numbers, extra = {}, set()
    for page in pages:
        found = FOOTER.findall(page.text) or FOOTER_URL.findall(page.text)
        if found:
            chapter, section = found[-1]
            numbers[page.number] = f"{int(chapter)}.{int(section)}"
        elif FOOTER_URL_EXTRA.search(page.text):
            extra.add(page.number)
    if len(numbers) < max(3, len(pages) // 2):
        return None
    titles: dict[str, str] = {}
    for page in pages:
        for chapter, section, title in TITLE_LINE.findall(page.text):
            titles.setdefault(f"{int(chapter)}.{int(section)}", title)
    first, last = min(numbers), max(numbers)
    while last + 1 in extra:  # the last chapter's summary pages follow its last section
        last += 1
    sections, current = {}, None
    for page in pages:
        if not first <= page.number <= last:
            continue
        number = numbers.get(page.number, current)
        current = number
        sections[page.number] = Section(number, f"{number}: {titles[number]}" if number in titles else number)
    return sections
