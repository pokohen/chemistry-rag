from dataclasses import replace
from threading import Event
from types import SimpleNamespace as NS

import anthropic
import pytest
from PIL import Image

from rag.config import Config
from rag.generate import build_content, generate, image_block
from rag.retrieve import Hit
from rag.verify import Claim, Verification, verification_content, verify_answer
from test_tool import Streams, response


@pytest.mark.parametrize("verdict", ["supported", "unsupported", "sources_conflict", "knowledge_conflict"])
def test_schema_round_trip(verdict):
    result = Verification(
        overall="ok" if verdict == "supported" else "check",
        claims=[Claim(text="결합각은 109.5°", verdict=verdict, reason="문서의 값입니다.", sources=["Book p3"])],
    )
    assert Verification.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("mode", ["on", "off", "error"])
def test_verify_order_and_answer_survives(tmp_path, monkeypatch, mode):
    answer = NS(type="text", text="문서에서 확인할 수 없습니다.", citations=[])
    client = NS(beta=NS(messages=Streams(response("end_turn", answer))))
    config = Config(500, .15, 72, "fake", 1024, tmp_path / "rag.db", tmp_path, image_mode="off")
    called = []

    def fake_verify(client, question, text, messages):
        called.append(text)
        if mode == "error":
            raise anthropic.APIConnectionError(request=None)
        return {"status": "done", "overall": "ok", "claims": [], "elapsed": 99, "usage": {}}

    monkeypatch.setattr("rag.generate.verify_answer", fake_verify)
    events = generate(client, None, [], "question", replace(config, verify="off" if mode == "off" else "on"), Event())
    assert next(events)["type"] == "citations"
    if mode != "off":
        assert next(events) == {"type": "verify", "data": {"status": "running"}}
        assert not called
        result = next(events)
        assert result["type"] == "verify"
        assert result["data"]["status"] == ("error" if mode == "error" else "done")
        assert called == [answer.text]
    usage, done = events
    assert usage["type"] == "usage" and usage["data"]["elapsed"] < 99
    assert done["type"] == "done"
    assert bool(called) == (mode != "off")


def test_verification_prompt_reuses_text_and_both_image_modes(tmp_path):
    path = tmp_path / "page.png"
    Image.new("RGB", (2000, 1000)).save(path)
    hit = Hit(1, "exact chunk text", {"page": 3, "section": "1.1"}, 1, "book.pdf", 1, 1, 0.1)
    initial = build_content([hit], "original question", [(1, "book.pdf", 3, path)])
    tool_image = image_block(path)
    tool_label = {"type": "text", "text": "[D1] book p4"}
    messages = [
        {"role": "user", "content": initial},
        {"role": "assistant", "content": []},
        {"role": "user", "content": [
            {"is_error": True, "content": "unavailable"},
            {"content": [tool_image, tool_label]},
        ]},
    ]
    content = verification_content("original question", "final answer", messages)
    assert content == [
        {"type": "text", "text": "Question:\noriginal question\n\nAnswer:\nfinal answer"},
        {"type": "text", "text": "Source: [D1] book p3 §1.1\nexact chunk text"},
        initial[1], initial[2], tool_image, tool_label,
    ]
    assert content[2] is initial[1] and content[4] is tool_image


def test_verifier_uses_structured_output_and_handles_refusal():
    def parse(**options):
        assert options["model"] == "claude-sonnet-5-5"
        assert options["output_config"] == {"effort": "low"}
        assert options["output_format"] is Verification
        assert options["max_tokens"] == 4000
        assert options["fallbacks"] == "default"
        assert options["betas"] == ["server-side-fallback-2026-07-01"]
        assert "thinking" not in options
        return NS(stop_reason="refusal", parsed_output=None)

    client = NS(beta=NS(messages=NS(parse=parse)))
    assert verify_answer(client, "question", "answer", [{"content": []}])["status"] == "error"
