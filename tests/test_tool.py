from contextlib import closing, contextmanager
from threading import Event
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from rag.config import Config
from rag.db import open_db
from rag.generate import generate
from rag.retrieve import Hit


def response(reason, *content):
    return NS(stop_reason=reason, content=list(content), usage=NS(
        input_tokens=10, output_tokens=5, cache_read_input_tokens=2, cache_creation_input_tokens=1))


class Streams:
    def __init__(self, *messages):
        self.messages = iter(messages)
        self.requests = []

    @contextmanager
    def stream(self, **options):
        self.requests.append((list(options["messages"]), options))
        message = next(self.messages)
        yield FakeStream(message)


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __iter__(self):
        return iter([])

    def get_final_message(self):
        return self.message


def run(tmp_path, *messages):
    streams = Streams(*messages)
    client = NS(beta=NS(messages=streams))
    config = Config(500, .15, 150, "fake", 1024, tmp_path / "rag.db", tmp_path,
                    image_mode="tool", image_pages=1, verify="off")
    with closing(open_db(config.db_path, "fake")) as conn:
        image = tmp_path / "1.png"
        Image.new("RGB", (4, 4)).save(image)
        conn.execute("INSERT INTO documents VALUES (1, 'book.pdf', 'pdf', 'Book', 'hash', NULL)")
        conn.execute("INSERT INTO page_images VALUES (1, 1, ?, 1)", (str(image),))
        hit = Hit(1, "text", {"page": 1}, 1, "book.pdf", None, None, 0.0, name="Book")
        events = list(generate(client, conn, [hit], "question", config, Event()))
    return events, streams.requests


def tool(id, page):
    return NS(type="tool_use", id=id, name="view_page", input={"doc": "D1", "page": page})


def test_tool_turn_preserves_blocks_and_validates_requests(tmp_path):
    initial = response("tool_use", NS(type="thinking"), tool("a", 5), tool("b", 1), tool("c", 1))
    events, requests = run(tmp_path, initial, response("end_turn"))
    assert [event["type"] for event in events] == ["page_view", "citations", "_answer", "usage", "done"]
    assert events[-2]["data"]["input_tokens"] == 20
    first, second = requests
    assert "tool_choice" not in first[1]
    assert first[1]["tools"][0]["strict"] is True
    assert first[0][0]["content"][0]["title"] == "[D1] Book p1"
    assert first[0][0]["content"][-1] == {"type": "text", "text": "question"}
    assert second[0][1]["content"] is initial.content
    invalid, valid, capped = second[0][2]["content"]
    assert invalid["is_error"]
    assert valid["content"][0]["source"]["media_type"] == "image/png"
    assert valid["content"][1]["text"] == "[D1] Book p1"
    assert "D1" in invalid["content"]  # tells Claude which references exist
    assert capped["content"] == "page limit reached, answer from what you have"


@pytest.mark.parametrize(("reason", "event_type"), [("refusal", "refusal"), ("max_tokens", "error")])
def test_tool_does_not_execute_after_terminal_model_stop(tmp_path, reason, event_type):
    events, requests = run(tmp_path, response(reason, tool("a", 1)))
    assert len(requests) == 1
    assert [event["type"] for event in events] == ["usage", event_type]
