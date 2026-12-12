import math
import re
from collections import Counter

from rag.loaders.pdf import Page, section_heading


LINE_END_PUNCTUATION = ")]}.!?。！？,;:…"
HANGUL_WRAP = re.compile(rf"(?<=[가-힣{re.escape(LINE_END_PUNCTUATION)}])\n(?=[가-힣])")
SPACE_AFTER = set("을를이가은는의에로고서며과와도만및등" + LINE_END_PUNCTUATION)
PUNCTUATION_LINE = re.compile(r"[.!?。！？,;:]+")
# Several short Hangul-only lines can indicate split or reordered text objects.
FRAGMENT_RUN = re.compile(r"(?:^|\n)[가-힣]{1,3}\n[가-힣]{1,3}\n[가-힣]{1,3}(?:\n|$)")
# LibreTexts exports keep MathJax counters such as "Example \(\PageIndex{1}\)".
PAGE_INDEX = re.compile(r"\\\(\s*\\PageIndex\{(\d+)\}\s*\\\)")


def strip_page_index(text: str) -> str:
    return PAGE_INDEX.sub(r"\1", text)


# LibreTexts boilerplate repeated on many pages: per-page license notes,
# placeholders for videos that a PDF cannot play, and "219 (10.1.1)" footers.
# A LibreTexts license note, matched on text whose line breaks were joined:
# "This page titled X is shared under a CC BY-NC-SA 4.0 license and was
# authored, remixed, and/or curated by Y [via source content ... LibreTexts platform]."
LICENSE_SENTENCE = re.compile(
    r"This page titled .{1,300}? is shared under (?:a |an )?.{0,60}?license and was authored, remixed, "
    r"and/or curated by [^.]{1,160}?(?: via source content that was edited to the style and standards "
    r"of the LibreTexts platform)?\.")
LICENSE_LINES = 5  # a note wraps over at most this many lines
MEDIA_PLACEHOLDER = re.compile(
    r"^\s*(?:This interactive element is not available in this format\..*|View this YouTube Video online"
    r"|YouTube Video|Visit the link or scan the QR code.*)\s*$\n?", re.M)
PAGE_FOOTER = re.compile(r"^\s*\d{1,4}\s+\(\d{1,2}(?:\.\d+){1,3}\)\s*$\n?", re.M)
# "2.4.2   https://chem.libretexts.org/@go/page/474096" — remove only the footer, since
# extraction sometimes glues the following words onto the same line.
# A footer is "<section>.<page>" or a bare page number set far apart from the link
# (a layout gap), so a numbered reference like "2 https://…" in prose survives.
PAGE_URL_FOOTER = re.compile(
    r"^[ \t]*(?:\d{1,2}(?:\.(?:\d{1,3}|[A-Z]{1,3})){1,3}[ \t]+|\d{1,3}[ \t]{10,})"
    r"https?://(?:[a-z0-9-]+\.)?libretexts\.org/@go/page/(?:\d{6}|\d{5}(?!\d))[ \t]*", re.M)


def _strip_license_notes(text: str) -> str:
    """Remove whole lines that together form one license note, and nothing else."""
    lines = text.split("\n")
    keep = [True] * len(lines)
    for start, line in enumerate(lines):
        if "This page titled" not in line:
            continue
        for end in range(start, min(start + LICENSE_LINES, len(lines))):
            if not lines[end].strip() and end > start:
                break  # a blank line ends the note
            joined = re.sub(r"\s+", " ", " ".join(lines[start:end + 1])).replace("and/ or", "and/or")
            match = LICENSE_SENTENCE.search(joined)
            if match:
                prefix = joined[:match.start()].strip()
                if prefix:  # keep text that shares the first line
                    lines[start] = line[:line.find("This page titled")].rstrip()
                    keep[start] = True
                    start_drop = start + 1
                else:
                    start_drop = start
                for k in range(start_drop, end + 1):
                    keep[k] = False
                break
    return "\n".join(line for line, kept in zip(lines, keep) if kept)


def strip_boilerplate(text: str) -> str:
    text = _strip_license_notes(text)
    for pattern in (MEDIA_PLACEHOLDER, PAGE_FOOTER, PAGE_URL_FOOTER):
        text = pattern.sub("", text)
    return text


def join_korean_wraps(text: str) -> str:
    return HANGUL_WRAP.sub(lambda match: " " if text[match.start() - 1] in SPACE_AFTER else "", text)


def normalized_line(line: str) -> str:
    return " ".join(line.split())


def edge_key(line: str) -> str:
    return re.sub(r"\s+(?:[-–]\s*)?\d+(?:\.\d+)?$", "", line).casefold()


def clean_pages(pages: list[Page]) -> tuple[list[Page], list[int]]:
    edge_counts: Counter[str] = Counter()
    page_lines = []
    for page in pages:
        lines = [normalized_line(line) for line in strip_boilerplate(strip_page_index(page.text)).splitlines()]
        page_lines.append(lines)
        nonempty = [line for line in lines if line]
        edges = nonempty[:2] + nonempty[-2:]
        edge_counts.update({
            edge_key(line) for line in edges
            if len(line) >= 5 and section_heading(line) is None
        })

    minimum = max(2, math.ceil(len(pages) / 2))
    repeated = {key for key, count in edge_counts.items() if count >= minimum}
    cleaned = []
    scrambled = []
    for page, lines in zip(pages, page_lines):
        nonempty = [index for index, line in enumerate(lines) if line]
        edges = set(nonempty[:2] + nonempty[-2:])
        last = nonempty[-1] if nonempty else -1
        kept = []
        for index, line in enumerate(lines):
            if index == last and line == str(page.number):
                continue
            if index in edges and (
                ("libretexts.org/" in line.lower() and line.startswith(("http://", "https://")))
                or (len(line) >= 5 and edge_key(line) in repeated and section_heading(line) is None)
            ):
                continue
            kept.append(line)

        text = "\n".join(kept).strip()
        if FRAGMENT_RUN.search(text):
            scrambled.append(page.number)
        # Blank lines and section heading lines delimit paragraphs.
        paragraphs = []
        prose = []
        for line in text.split("\n"):
            if not line or section_heading(line):
                if prose:
                    paragraphs.append(join_korean_wraps("\n".join(prose)))
                    prose = []
                if line:
                    paragraphs.append(line)
            elif PUNCTUATION_LINE.fullmatch(line):
                if prose:
                    prose[-1] += line
                elif paragraphs:
                    paragraphs[-1] += line
                else:
                    prose.append(line)
            else:
                prose.append(line)
        if prose:
            paragraphs.append(join_korean_wraps("\n".join(prose)))
        cleaned.append(Page(page.number, "\n\n".join(paragraphs), page.has_figures))
    return cleaned, scrambled
