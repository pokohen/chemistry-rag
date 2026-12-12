from rag.chunking import chunk_pages, estimate_tokens
from rag.cleanup import clean_pages
from rag.loaders.pdf import Page


def test_overlap_sections_and_locators():
    pages = [
        Page(3, "1.6 sp3 Hybrid Orbitals\n" + " ".join(f"a{i:03}" for i in range(55)), False),
        Page(4, " ".join(f"a{i:03}" for i in range(55, 100)), False),
        Page(5, "1.7: Ethane\n" + " ".join(f"b{i:03}" for i in range(35)), False),
    ]
    cleaned, _ = clean_pages(pages)
    chunks = chunk_pages(cleaned, size=70, overlap=0.15)
    assert len(chunks) == 3
    first, second, third = chunks
    assert first.locator == {"page": 3, "section": "1.6"}
    assert second.locator == {"page": 3, "section": "1.6", "pages": [3, 4]}
    assert third.locator == {"page": 5, "section": "1.7"}
    assert first.text.startswith("[1.6 sp3 Hybrid Orbitals]\n")
    assert third.text.startswith("[1.7: Ethane]\n")
    first_words = first.text.split("\n", 1)[1].split()
    second_words = second.text.split("\n", 1)[1].split()
    assert first_words[-9:] == second_words[:9]
    assert "b000" not in first.text + second.text
    assert "a099" not in third.text
    assert all(0 < chunk.token_count == estimate_tokens(chunk.text) <= 70 for chunk in chunks)


def test_paragraph_preferred_over_hard_cut():
    pages = [Page(1, ("one " * 40).strip() + "\n\n" + ("two " * 40).strip(), False)]
    chunks = chunk_pages(pages, size=50, overlap=0.15)
    assert chunks[0].text.endswith("one")
    assert "two" not in chunks[0].text
    assert chunks[1].text.split("\n", 1)[1].startswith("one")


def test_section_headings_reject_table_rows_and_accept_hyphen_numbers():
    from rag.loaders.pdf import section_heading

    assert section_heading("2.06 J g-1 K-1 DHfusion 6.01 kJ mol-1") is None
    assert section_heading("70.6 s 122 s 99.762% 0.038%") is None
    assert section_heading("10.1: AQUATIC CHEMISTRY").number == "10.1"
    assert section_heading("15-1. 방향족 화합물의 명명 (Naming Aromatic Compounds)").number == "15.1"
    assert section_heading("1.6 sp3 혼성 오비탈과 메테인의 구조").number == "1.6"
    assert section_heading("1. E1 반응의 개념") is None  # a numbered list item, not a section
    assert section_heading("11-8. E2 반응과 중수소 동위원소 효과 (The E2 Reaction)").number == "11.8"


def test_section_numbers_never_go_backwards():
    pages = [
        Page(1, "3.2 Gas Laws\n\n" + " ".join(f"a{i:03}" for i in range(40)), False),
        Page(2, "1.5 Moles of gas in the table above\n\n" + " ".join(f"b{i:03}" for i in range(40)), False),
    ]
    chunks = chunk_pages(pages, size=500, overlap=0.15)
    assert {chunk.locator["section"] for chunk in chunks} == {"3.2"}
    assert "1.5 Moles of gas" in chunks[0].text  # kept as text, not a new section


def test_short_section_tail_is_merged_into_the_previous_chunk():
    words = " ".join(f"w{i:03}" for i in range(530))
    chunks = chunk_pages([Page(1, "2.1 Water\n\n" + words, False)], size=500, overlap=0.0)
    assert len(chunks) == 1 and chunks[0].text.rstrip().endswith("w529")


def test_libretexts_boilerplate_is_removed():
    from rag.cleanup import strip_boilerplate

    text = (
        "Natural waters contain solutes.\n"
        "This page titled 10.1: Aquatic Chemistry is shared under a CC BY-NC-SA 4.0 license and was authored,\n"
        "remixed, and/or curated by Seth Yates via source content that was edited to the style and standards of the\n"
        "LibreTexts platform.\n"
        "219 (10.1.1)\n"
        "This interactive element is not available in this format. Visit the link or scan the QR code to access it online.\n"
        "View this YouTube Video online\n"
        "The pH typically ranges from 6 to 9.\n"
    )
    cleaned = strip_boilerplate(text)
    assert "license" not in cleaned and "YouTube" not in cleaned and "(10.1.1)" not in cleaned
    assert "Natural waters contain solutes." in cleaned and "ranges from 6 to 9" in cleaned


def test_footer_sections_map_pages_and_leave_out_book_matter():
    from rag.loaders.pdf import footer_sections

    pages = [Page(1, "ENVIRONMENTAL CHEMISTRY", False),
             Page(2, "TABLE OF CONTENTS\n1.1: What is chemistry?\n1.2: What is the Environment?", False)]
    pages += [Page(n, f"text\n{n} (1.1.{n})", False) for n in range(3, 6)]
    pages += [Page(n, f"text\n{n} (1.2.{n})", False) for n in range(6, 9)]
    pages += [Page(9, "Index\nacid rain 12", False)]
    sections = footer_sections(pages)
    assert sorted(sections) == list(range(3, 9))
    assert sections[3].number == "1.1" and sections[3].title == "1.1: What is chemistry?"
    assert sections[8].number == "1.2"


def test_table_of_contents_does_not_swallow_the_sections():
    contents = "\n\n".join(f"15-{n}. 제목 {n}번 (Title {n})" for n in range(1, 5))
    body = "\n\n".join(f"15-{n}. 제목 {n}번 (Title {n})\n\n" + " ".join(f"s{n}w{i}" for i in range(30)) for n in range(1, 5))
    chunks = chunk_pages([Page(1, contents + "\n\n" + body, False)], size=500, overlap=0.15)
    assert [chunk.locator["section"] for chunk in chunks] == ["15.1", "15.2", "15.3", "15.4"]


def test_contents_with_wrapped_titles_is_still_recognised():
    contents = ("7-1. 알켄의 제법 (Industrial preparation)\n\n7-2. 불포화도 계산 (Calculating degree\n\n"
                "of unsaturation)\n\n7-3. 알켄의 명명 (Naming alkenes)\n\n7-4. 시스-트랜스 이성질 (Cis-Trans)")
    pages = [Page(1, contents, False)]
    pages += [Page(n + 1, f"7-{n}. 제목 {n} (Title)\n\n" + " ".join(f"s{n}w{i}" for i in range(40)), False)
              for n in range(1, 5)]
    chunks = chunk_pages(pages, size=500, overlap=0.15)
    assert [chunk.locator["section"] for chunk in chunks if chunk.locator["section"]] == ["7.1", "7.2", "7.3", "7.4"]
