import base64
from contextlib import closing, nullcontext
from io import BytesIO
from threading import Event
from types import SimpleNamespace

from PIL import Image

from rag.config import Config
from rag.db import open_db
from rag.generate import HISTORY_PROMPT, SYSTEM_PROMPT, build_content, citation_data, generate, resolve_page, select_pages
from rag.retrieve import Hit
from rag.verify import USAGE_FIELDS, verification_content


def hit(rank, first, last):
    return Hit(rank, "excerpt", {"page": first, "pages": [first, last], "section": "1.1"},
               1, "café.pdf", rank, rank, 2 / (60 + rank))


def test_auto_shares_budget_across_figure_hits_and_reaches_rank_six(tmp_path):
    hits = [hit(1, 1, 3), hit(2, 4, 4), hit(3, 5, 5),
            hit(4, 2, 2), hit(5, 6, 6), hit(6, 72, 73)]
    debug = tmp_path / "debug" / "1"
    debug.mkdir(parents=True)
    (debug / "page-2.clean.txt").write_text("oxygen example")
    (debug / "page-3.clean.txt").write_text("example")
    (debug / "page-72.clean.txt").write_text("oxygen example")
    with closing(open_db(tmp_path / "rag.db", "fake")) as conn:
        conn.execute("INSERT INTO documents VALUES (1, 'café.pdf', 'pdf', 'Book', 'hash', NULL)")
        for page, figure in [(1, 1), (2, 1), (3, 1), (4, 0), (5, 1), (6, 0), (72, 0), (73, 1)]:
            path = tmp_path / f"{page}.png"
            Image.new("RGB", (2000, 1000), (page, 0, 0)).save(path)
            conn.execute("INSERT INTO page_images VALUES (1, ?, ?, ?)", (page, str(path), figure))
        chosen = select_pages(conn, hits, "oxygen example", 3, tmp_path)
        assert [item[2] for item in chosen] == [2, 5, 73]
        refs = {1: "D1"}
        assert resolve_page(conn, {"doc": "D1", "page": 73}, refs) == chosen[-1]
        assert resolve_page(conn, {"doc": "[d1]", "page": 73}, refs) == chosen[-1]
        assert resolve_page(conn, {"doc": "D1", "page": True}, refs) is None
        assert resolve_page(conn, {"doc": "D2", "page": 73}, refs) is None  # not given to Claude
        assert resolve_page(conn, {"file": "café.pdf", "page": 73}, refs) is None
        content = build_content(hits, "oxygen example", chosen)
        assert content[0]["title"] == "[D1] café p1–3 §1.1"
        assert content[0]["citations"] == {"enabled": True}
        for page, block in zip((2, 5, 73), content[6:-1], strict=True):
            assert block["type"] == "image"
            with Image.open(BytesIO(base64.b64decode(block["source"]["data"]))) as image:
                assert image.size == (1568, 784)
                assert image.getpixel((0, 0)) == (page, 0, 0)
        assert "1. [D1] café p2" in content[-1]["text"]


def test_citations_preserve_sentence_offsets():
    cite = SimpleNamespace(document_index=0, cited_text="some\ntext")
    message = SimpleNamespace(content=[
        SimpleNamespace(type="thinking"),
        SimpleNamespace(type="text", text="First. Second.", citations=[cite, cite]),
    ])
    [result] = citation_data(message, [hit(1, 2, 3)], {(1, 0): 6, (1, 1): 14},
                             [{"document_id": 1, "page": 3}])
    assert result["offsets"] == [6, 14]
    assert result["page"] == 3


def test_history_prompt_and_verification_sources(tmp_path):
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path,
                    image_mode="off", verify="off")
    hits = [hit(1, 1, 3)]
    requests = []

    class EmptyStream(list):
        def get_final_message(self):
            return SimpleNamespace(stop_reason="end_turn", content=[],
                                   usage=SimpleNamespace(**dict.fromkeys(USAGE_FIELDS, 0)))

    def stream(**request):
        requests.append(request)
        return nullcontext(EmptyStream())

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    list(generate(client, None, hits, "current", config, Event()))
    list(generate(client, None, hits, "current", config, Event(),
                  history=[("first", "one"), ("second", "two")]))
    assert requests[0]["system"][0]["text"] == SYSTEM_PROMPT
    assert requests[1]["system"][0]["text"] == SYSTEM_PROMPT + HISTORY_PROMPT
    [turn] = requests[1]["messages"]
    assert turn["role"] == "user"
    assert turn["content"][:2] == [
        {"type": "text", "text": "[이전 질문 1] first\n[이전 답변 1] one"},
        {"type": "text", "text": "[이전 질문 2] second\n[이전 답변 2] two",
         "cache_control": {"type": "ephemeral"}},
    ]
    assert turn["content"][2:] == requests[0]["messages"][0]["content"]
    assert [index for index, block in enumerate(turn["content"]) if "cache_control" in block] == [1]
    assert verification_content("current", "answer", [turn]) == verification_content(
        "current", "answer", requests[0]["messages"])


def test_new_and_legacy_image_config(tmp_path):
    path = tmp_path / "config.yaml"
    defaults = "chunk_size: 500\nchunk_overlap: 0.15\nrender_dpi: 150\nembed_model: fake\nembed_dim: 1024\ndb_path: rag.db\n"
    for setting, mode in (("", "auto"), ("images: on", "auto"), ("images: off", "off"),
                          ("image_mode: off", "off"), ("images: off\nimage_mode: tool", "tool")):
        path.write_text(defaults + setting)
        config = Config.load(path)
        assert config.image_mode == mode
        assert config.verify == "on"
    path.write_text(defaults + "verify: off")
    assert Config.load(path).verify == "off"
