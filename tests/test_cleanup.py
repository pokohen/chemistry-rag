from rag.cleanup import clean_pages
from rag.loaders.pdf import Page


def test_korean_wraps_and_punctuation():
    raw = "쌓음 원\n리(Aufbau principle)\n.\n파울\n리의 원리\n\n새 문단입니다."
    cleaned, scrambled = clean_pages([Page(4, raw, True)])
    assert cleaned[0].text == "쌓음 원리(Aufbau principle). 파울리의 원리\n\n새 문단입니다."
    assert not scrambled


def test_repeated_edge_lines_and_numbered_footers():
    header = "1장. 구조와 결합 (Structure and Bonding)"
    pages = [
        Page(i, f"{header} {i}\n\n{body}\n\nhttps://chem.libretexts.org/{i}\n{i}", False)
        for i, body in enumerate(["First page.", "Second page.", "Third page.", "Fourth page."], 1)
    ]
    cleaned, _ = clean_pages(pages)
    assert [page.text for page in cleaned] == ["First page.", "Second page.", "Third page.", "Fourth page."]


def test_repeat_threshold_and_body_english():
    sentence = "English hyphenated text\nkeeps its line break."
    pages = [
        Page(i, f"{'Recurring header' if i < 3 else f'Unique header {chr(65 + i)}'}\n\n{sentence}", False)
        for i in range(1, 5)
    ]
    cleaned, _ = clean_pages(pages)
    # The repeated text is in the footer window. Use a single page to
    # verify that English body text and line breaks are preserved.
    single, _ = clean_pages([Page(1, sentence, False)])
    assert single[0].text == sentence
    assert all("Recurring header" not in page.text for page in cleaned)
    assert cleaned[2].text.startswith("Unique header D")


def test_fragment_run_is_reported():
    _, suspected = clean_pages([Page(4, "두\n직으\n로", False)])
    assert suspected == [4]

def test_korean_wraps_preserve_word_boundaries():
    raw = "전자만을\n채울 수 있다)\n그리고 원\n리를 설명한다."
    cleaned, _ = clean_pages([Page(1, raw, False)])
    assert cleaned[0].text == "전자만을 채울 수 있다) 그리고 원리를 설명한다."


def test_strip_page_index_keeps_other_math():
    from rag.cleanup import strip_page_index

    text = r"Example \(\PageIndex{1}\) Draw it. Exercise \( \PageIndex{12} \): mass \(A = Z + N\)"
    assert strip_page_index(text) == r"Example 1 Draw it. Exercise 12: mass \(A = Z + N\)"
