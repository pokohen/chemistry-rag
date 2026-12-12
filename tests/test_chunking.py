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
