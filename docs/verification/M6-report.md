# M6 verification

## Offline duplicate threshold

Cosine similarities use normalized BAAI/bge-m3 embeddings in offline mode. The configured threshold is **0.977**. It accepts the exact repeats and the closest full-question paraphrase tested while excluding the sampled questions that request fewer or different facts. With the 0.92 fallback, two shorter methane questions would instead trigger reuse. The short methane-angle paraphrase and several looser paraphrases scored below both thresholds.

| Question A | Question B | Cosine |
| --- | --- | ---: |
| t16 | t16 (exact repeat) | 1.0000 |
| t21 | t21 (exact repeat) | 1.0000 |
| t16 | 메테인의 C–H 결합 길이와 결합 세기, H–C–H 결합각을 알려 주세요? | 0.9798 |
| t16 | 메테인의 C–H 결합은 얼마나 길고 강한가요? H–C–H 각도는 몇 도인가요? | 0.8959 |
| t16 | 메테인의 C–H 결합 길이, 결합 세기, 그리고 H–C–H 결합각을 알려 줘. | 0.8531 |
| 메테인의 결합각은? | 메테인 H-C-H 각도는 몇 도야? | 0.6118 |
| t21 | 아세틸렌 탄소 삼중 결합의 길이와 세기를 알려줘. | 0.7064 |
| t16 | t17 | 0.7550 |
| t16 | 메테인의 결합각은? | 0.7849 |
| t16 | 메테인의 C–H 결합 길이와 결합 세기는? | 0.9247 |
| t16 | 메테인의 C–H 결합 길이, H–C–H 결합각은? | 0.9743 |
| t16 | 그럼 암모니아는? | 0.3554 |
| t17 | t21 | 0.7137 |
| t16 | t21 | 0.7282 |

## Live verification

Ran the five requested questions in one Ego Lite browser tab against `uv run rag serve` with auto image mode. Translation and the separate verification call were off to keep the run within the Claude answer budget. Token counts below are the raw SSE usage fields.

| Request | Earlier exchanges sent | Input | Output | Cache read | Cache creation | Result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| t16 | 0 | 13,023 | 665 | 0 | 833 | 109 pm, 429 kJ/mol, 109.5° |
| t16 exact repeat | 1 | 0 | 0 | 0 | 0 | Duplicate, index 0, cosine 1.0000 |
| t16 close paraphrase | 1 | 0 | 0 | 0 | 0 | Duplicate, index 0, cosine 0.9798 |
| 그럼 암모니아는? | 1 | 11,515 | 1,280 | 0 | 1,523 | Carried forward the three methane properties, then gave a longer answer than requested |
| t21 | 2 | 13,009 | 1,054 | 1,523 | 936 | 120 pm and 965 kJ/mol, with cache reuse shown in the chat |

The duplicate link scrolled to and highlighted the earlier answer and loaded its four citations in the source panel. Reloading the browser yielded zero exchanges.

The fourth and final Claude call repeated the ammonia follow-up via curl after adding an instruction to keep short follow-ups to two or three sentences. It used 11,515 input tokens, 501 output tokens, 0 cache-read tokens and 1,555 cache-creation tokens. The response was shorter and still addressed the three properties from the earlier question. It included English source wording within the Korean response. The t21 cache reading above was measured before this prompt wording change.

- [Duplicate cards](screens/M6-duplicates.png)
- [Highlighted earlier answer and source panel](screens/M6-earlier-answer.png)
- [Cache reuse in the answer metrics](screens/M6-cache-reuse.png)

## Offline regression checks

- `uv run --offline pytest -q` passed 48 tests. Coverage includes history trimming, original request indices, refusal and error exclusion, zero-usage duplicate SSE, forced generation, image-mode mismatch, the legacy no-history API, prompt block order and cache marker, and document-only verification context.
- `npm run build`, `npm run type-check`, and `git diff --check` passed.
