# R9 — Bilingual reranking within 3 seconds

**Primary — test BGE-M3 token scoring → Sonnet 10 locally, keeping Sonnet 30 live during validation.** [R8](R8-bge-vs-sonnet.md) measured about 2.6 s from the Mac and 83%/80% expected-page R@1 (golden/cross-language), versus English BGE at 74%/100%. Verify server latency first. Measure shortlist recall before spending on cascade calls. **Fallback for full BGE fidelity — serve English BGE on a warm nearby GPU**, returning its ranking directly unless the cascade fits the deadline. No evidence supports promising full BGE in 3 s locally.

I interpret 3 s as warm p95 from the fused pool to the final six, including network and any Sonnet call. Translation and retrieval are separate. R8 times are approximate, not p95. Costs below exclude the shared $0.001 translation. This is a desk review with no server runs.

## Does 134 s make sense?

Yes, plausibly. At 512 tokens the [24-layer, width-1024 model](https://huggingface.co/BAAI/bge-reranker-v2-m3/blob/main/config.json) needs roughly 335 GFLOP per pair for matrix multiplies (24 × (24Ld² + 4L²d), counting multiply-add as two). That implies ~75 GFLOP/s across two cores at 134 s for 30. The 47 s for 10 is nearly proportional. **The gap is 45×**, even excluding the 59 s load. At the observed rate even one full pair exceeds budget.

1. Check memory and CPU during warm inference first. Roughly 2.3 GB of fp32 weights alone leave little of 2.8 GB free for activations and runtime. Check peak RSS, available memory, swap, major faults, CPU utilization and cgroup limits. Keep one resident instance per host if it fits. The lazy loader caches only within a BgeReranker object.
2. Check credit mode, CPUCreditBalance and surplus charges. [T4g.medium](https://aws.amazon.com/ec2/instance-types/t4/) has a 20% baseline per core. Depleted Standard can throttle, Unlimited can incur charges. Compare burst and sustained runs.
3. Inspect Torch build, BLAS kernels and actual padded BGE token lengths. A 512 cap need not imply fixed padding. Try 1/2 intra-op threads, inter-op 1, no nested BLAS parallelism, batches 1/2/4/8 and length bucketing. Near-full chunks limit padding savings. Keep fp32 as control. Avoid assuming accelerated bf16 on Graviton2.

## Ranked experiments

Speed ranges are planning estimates versus warm 134 s unless marked measured. Gains overlap. Local options add CPU and possible credit charges.

| Priority and option | Likely effect | Accuracy risk | Effort and cost |
|---|---|---|---|
| 1. Existing Sonnet 30 | ~52× by Mac timing, little tail margin | Strong golden, two cross-language misses at rank one | Low, $0.039/query |
| 2. English [BGE-M3](https://huggingface.co/BAAI/bge-m3) sparse + ColBERT MaxSim over 30 → Sonnet 10 | Target ≤1 s local plus ~1.6 s Mac Sonnet time, ~52× combined if achieved | Unknown shortlist recall. Compare simple RRF 10 → Sonnet first | Medium, $0.013/query. Precompute passage outputs offline, reuse query forward with extra heads. Dense vectors alone cannot recover token scores. At 3,331 × 465 × 1,024 fp16 values, ~3.2 GB disk. Read only selected rows |
| 3. Warm GPU service, same model and 30 pairs | Mac MPS measured ~56×. Require ≥10 pairs/s including RPC, ≥22 for cascade at 1.6 s Sonnet | Lowest model drift. Cascade R8 94%/80%, MRR 0.97 golden | Medium, GPU hourly or per request plus optional $0.013. Check data policy, queue and cold starts |
| 4. [Multilingual MiniLM](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) with 128–192 token pairs, optionally INT8 | ~10–14× less encoder arithmetic at equal length, ~30–55× with shorter inputs. Wall speed uncertain | High. Verify Korean passages explicitly, consider bilingual teacher distillation if needed | Medium to high, local |
| 5. Full BGE with fewer/shorter pairs | 10 pairs measured ~2.9× at full length. 10 × 128 projects ~12× or ~11 s | High. Compare head vs best matching sentence window, reserve question tokens, retain full text downstream | Low, local |
| 6. Threads/batches then [ORT dynamic INT8](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) | Tuning ~1–2× absent faults, INT8 ~1–3× vs tuned fp32, possible slowdown | Usually lower than truncation, check near ties | Low–medium. Export off-host with external data, verify Python 3.12 ARM64 wheel, profile quantized MatMul coverage and RSS |
| 7. Larger C7g/C8g | 8 vCPU gives ~4× core scaling ideally at equal per-core speed, less if bandwidth bound. Test native bf16 kernels on [C7g](https://aws.amazon.com/ec2/instance-types/c7g/) or newer | Low for fp32 | Medium, higher hourly bill, steady CPU. Same-size swap unlikely to close gap |
| 8. Cache or skip on strong bilingual agreement | Near-zero on hits/skips, unchanged miss latency | Cache by scope, translation, content and model/config versions. Validate skip threshold separately, translated RRF alone scored 51%/90% | Low, saves calls only on covered traffic |

## Decision test

- **Offline first.** Freeze R8 translations and 30 IDs/texts per question. Replay 35 golden and 10 cross-language separately with eval_retrieval.py modes bge_en, cascade_en and rerank as controls. Measure expected-page retention@10 before Sonnet, R@1/3/6, MRR, paired losses and actual cost. BGE kept 35/35 after scoring 30. RRF top 10 has no such guarantee. Reject shortlist losses against BGE on either set. Repeat Sonnet three times and inspect disagreements.
- **Server validation for finalists.** Time cold start separately, warm up, then replay at least 100 mixed requests with app resident, serial and at expected concurrency. Record p50/p95, tokenization, inference, disk, RPC, queue, retries, fallback rate and resource counters above. Include cache misses and sustained credit behavior. Report end-to-end separately. For GPU compare hourly cost divided by actual queries/hour against $0.026 saved per cascade.
- **Proposed gates.** Require p95 ≤3 s. Aim for cascade 33/35 and 8/10 at rank one, or standalone BGE 26/35 and 10/10. Track R@6 against the corresponding R8 row. Sonnet 30 matches neither complete target, so retain it as the existing compromise pending validation. Expand the bilingual holdout before rollout since one cross-language result moves recall ten points.

---

## Measurements after this review (Claude, 2026-12-15)

**Server timing, bge-reranker-v2-m3, t4g.medium, 2 threads (one question, warm):**

| Variant | 10 pairs | 30 pairs |
|---|---|---|
| torch fp32, 512 tokens (R8) | 47 s | 134 s |
| torch fp32, 256 tokens | 30 s | – |
| ONNX dynamic int8, 512 | 20 s | 58 s |
| ONNX int8, 384 | 15 s | 47 s |
| ONNX int8, 256 | 9 s | 28 s |

int8 load time 1.5 s (543 MB file vs 2.3 GB fp32). CPU is Neoverse-N1 (asimddp for int8, no bf16).

**Accuracy on the R8 pools (English question, stored R8 translations, no API calls; 35 golden answerable / 10 cross-language):**

| Scorer | Golden R@1 | R@3 | R@6 | MRR | Answer kept in top 10 | Cross-lang R@1 |
|---|---|---|---|---|---|---|
| bge-reranker fp32 512 | 74% | 86% | 94% | 0.82 | 35/35 | 100% |
| bge-reranker int8 512 | 71% | 89% | 97% | 0.82 | 35/35 | 100% |
| bge-reranker int8 384 | 66% | 80% | 94% | 0.75 | 35/35 | 100% |
| bge-reranker int8 256 | 60% | 77% | 100% | 0.72 | 35/35 | 100% |
| bge-m3 dense only | 60% | 83% | 94% | 0.73 | 33/35 | 100% |
| bge-m3 sparse only | 51% | 94% | 100% | 0.72 | 35/35 | 100% |
| bge-m3 ColBERT only | 71% | 89% | 97% | 0.81 | 34/35 | 100% |
| **bge-m3 ColBERT+sparse+dense (0.4/0.2/0.4)** | **77%** | 89% | 94% | **0.84** | 34/35 | 100% |
| (RRF order, no rerank) | – | – | – | – | 34/35 | – |

**Reading:** int8 keeps accuracy and is 2.3× faster but still ~20× from 3 s on this CPU;
truncation costs R@1. bge-m3's own three scores, combined, match the dedicated reranker
(77% vs 74% R@1) and only need one short query forward at answer time if the passage
token vectors are precomputed — the only measured path that fits the current server.
