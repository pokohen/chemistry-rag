"""Per-model token prices (USD per million tokens) and cost helpers."""

USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
ANSWER_MODEL = "claude-opus-5-5"
JUDGE_MODEL = "claude-sonnet-5-5"
# input, output, cache read, cache write (5-minute TTL = 1.25x input)
PRICES = {
    ANSWER_MODEL: dict(zip(USAGE_FIELDS, (4, 20, .20, 5), strict=True)),
    JUDGE_MODEL: dict(zip(USAGE_FIELDS, (2, 10, .10, 2.5), strict=True)),
}
# Which model each pipeline stage runs on.
STAGE_MODELS = {"translate": JUDGE_MODEL, "rerank": JUDGE_MODEL, "answer": ANSWER_MODEL, "verify": JUDGE_MODEL}


def usage_cost(model: str, usage: dict | None) -> float:
    usage = usage or {}
    return sum(price * (usage.get(key) or 0) for key, price in PRICES[model].items()) / 1e6


def add_usage(total: dict, usage: dict | None) -> dict:
    for key in USAGE_FIELDS:
        total[key] = total.get(key, 0) + ((usage or {}).get(key) or 0)
    return total


def stage_cost(stages: dict[str, dict]) -> float:
    return sum(usage_cost(STAGE_MODELS[stage], usage) for stage, usage in stages.items())
