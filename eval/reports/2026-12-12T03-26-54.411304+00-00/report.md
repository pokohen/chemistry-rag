# RAG 평가

상태 — 완료

## 설정

- 날짜 (UTC) — 2026-12-12T03:26:54.411304+00:00
- 기준 커밋 — `5657686ca68f98b954c24cdd0cbb4b9c79df0871`
- 모델 — 답변 `claude-opus-5-5`, 검증·채점 `claude-sonnet-5-5`
- `final_k=6`, `bm25_k=20`, `vec_k=20`, `image_pages=3`, `verify=on`, `query_translate=off`, `embed_model=BAAI/bge-m3`
- 인덱스 — 문서 2개 · 청크 113개 · 페이지 110개
- 전체 API 사용량 추정 비용 (채점·채점기 검사 포함) — $9.3927

## 검색

| 유형 | 문항 수 | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---:|---:|---:|---:|---:|
| 전체 | 35 | 8.6% | 42.9% | 74.3% | 0.301 |
| 텍스트 | 25 | 12.0% | 48.0% | 72.0% | 0.324 |
| 그림 | 10 | 0.0% | 30.0% | 80.0% | 0.245 |

### 상위 6개 검색 실패

- t07 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p20 · 검색 유기화학_1장_구조와결합.pdf p11–12, 유기화학_1장_구조와결합.pdf p19–20, 유기화학_1장_구조와결합.pdf p2–4, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p4–6, 유기화학_1장_구조와결합.pdf p16–17
- t08 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p18 · 검색 유기화학_1장_구조와결합.pdf p2–4, 유기화학_1장_구조와결합.pdf p4–6, 유기화학_1장_구조와결합.pdf p19–20, 유기화학_1장_구조와결합.pdf p11–12, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p18–18
- t09 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p23 · 검색 유기화학_1장_구조와결합.pdf p5–6, 유기화학_1장_구조와결합.pdf p7–8, 유기화학_1장_구조와결합.pdf p6–7, 유기화학_1장_구조와결합.pdf p4–6, 유기화학_1장_구조와결합.pdf p1–2, 유기화학_1장_구조와결합.pdf p2–4
- t12 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p36 · 검색 유기화학_1장_구조와결합.pdf p7–8, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p6–7, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p34–35, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p39–39, 유기화학_1장_구조와결합.pdf p18–18
- t18 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p56 · 검색 유기화학_1장_구조와결합.pdf p11–12, 유기화학_1장_구조와결합.pdf p16–17, 유기화학_1장_구조와결합.pdf p8–10, 유기화학_1장_구조와결합.pdf p14–15, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p62–63, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p61–62
- t22 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p65 · 검색 유기화학_1장_구조와결합.pdf p11–12, 유기화학_1장_구조와결합.pdf p16–17, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p10–11, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p61–62, 유기화학_1장_구조와결합.pdf p6–7
- t24 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p71 · 검색 유기화학_1장_구조와결합.pdf p19–20, 유기화학_1장_구조와결합.pdf p11–12, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p10–11, 유기화학_1장_구조와결합.pdf p16–17, 유기화학_1장_구조와결합.pdf p20–20
- i07 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p31 · 검색 유기화학_1장_구조와결합.pdf p7–8, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p39–39, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p38–39, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p36–38, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p35–37, 유기화학_1장_구조와결합.pdf p8–10
- i10 · 기대 LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p59 · 검색 유기화학_1장_구조와결합.pdf p18–18, 유기화학_1장_구조와결합.pdf p19–20, 유기화학_1장_구조와결합.pdf p14–15, 유기화학_1장_구조와결합.pdf p2–4, 유기화학_1장_구조와결합.pdf p12–13, 유기화학_1장_구조와결합.pdf p16–17

## 모드 비교

유형별 정답률은 엄격 / 가중(부분 정답 0.5점) 순이다. 오류는 0점으로 계산한다. 총시간은 사전 계산한 질문 임베딩으로 검색을 시작해 검증 결과를 받을 때까지다. 문항당 토큰·비용은 답변과 검증을 포함한다. 캐시 쓰기 단가는 기본 입력 단가의 1.25배로 계산했다. 입력 토큰에는 캐시 읽기와 쓰기가 포함된다. 첫 토큰이 기록된 실행의 p90은 최근접 순위로 계산한다.

| 모드 | 완료/오류 | 텍스트 | 그림 | 문서에 없음 | 첫 토큰 평균 (초) | 첫 토큰 p90 (초) | 총시간 평균 (초) | 평균 입력 토큰 | 평균 출력 토큰 | 문항당 비용 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| off | 40/0 | 84.0% / 90.0% | 10.0% / 10.0% | 100.0% / 100.0% | 2.80 | 5.13 | 11.81 | 11,730 | 1,331 | $0.0544 |
| auto | 40/0 | 84.0% / 86.0% | 30.0% / 35.0% | 100.0% / 100.0% | 3.33 | 4.96 | 13.95 | 25,757 | 1,440 | $0.0980 |
| tool | 40/0 | 88.0% / 92.0% | 80.0% / 80.0% | 100.0% / 100.0% | 4.88 | 12.21 | 12.28 | 17,853 | 1,301 | $0.0718 |

## 문항별 결과

✓ 정답 · △ 부분 정답 · ✗ 오답 · ∅ 문서 근거 없음 · E 오류 · — 미실행

| 문항 | off | auto | tool | tool에서 열어 본 쪽 |
|---|---:|---:|---:|---|
| t01 | ✓ | ✓ | ✓ | — |
| t02 | ✓ | ✓ | ✓ | — |
| t03 | ✓ | ✓ | ✓ | — |
| t04 | ✓ | ✓ | ✓ | — |
| t05 | △ | ✗ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p13, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p12 |
| t06 | ✓ | ✓ | ✓ | — |
| t07 | △ | △ | △ | — |
| t08 | ✓ | ✓ | ✓ | — |
| t09 | ✓ | ✓ | ✓ | — |
| t10 | ✓ | ✓ | ✓ | — |
| t11 | ✓ | ✓ | ✓ | — |
| t12 | ✗ | ✗ | ✗ | — |
| t13 | ✓ | ✓ | ✓ | — |
| t14 | ✓ | ✓ | ✓ | — |
| t15 | ✓ | ✓ | ✓ | — |
| t16 | ✓ | ✓ | ✓ | — |
| t17 | ✓ | ✓ | ✓ | — |
| t18 | ✓ | ✓ | ✓ | 유기화학_1장_구조와결합.pdf p15, 유기화학_1장_구조와결합.pdf p17 |
| t19 | ✓ | ✓ | ✓ | — |
| t20 | ✓ | ✓ | ✓ | — |
| t21 | ✓ | ✓ | ✓ | — |
| t22 | ✓ | ∅ | ✓ | — |
| t23 | ✓ | ✓ | ✓ | — |
| t24 | △ | ✓ | △ | — |
| t25 | ✓ | ✓ | ✓ | — |
| i01 | ✗ | ✓ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p78 |
| i02 | ✗ | ✗ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p78, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p79 |
| i03 | ✗ | ∅ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p78, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p79 |
| i04 | ∅ | ∅ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p73 |
| i05 | ∅ | ✗ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p73 |
| i06 | ✗ | ✓ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p28 |
| i07 | ∅ | ✗ | ✗ | 유기화학_1장_구조와결합.pdf p7, 유기화학_1장_구조와결합.pdf p8, 유기화학_1장_구조와결합.pdf p9 |
| i08 | ✓ | ✓ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p31 |
| i09 | ✗ | △ | ✓ | LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p59, LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf p60 |
| i10 | ∅ | ∅ | ∅ | 유기화학_1장_구조와결합.pdf p15, 유기화학_1장_구조와결합.pdf p14 |
| u01 | ✓ | ✓ | ✓ | — |
| u02 | ✓ | ✓ | ✓ | — |
| u03 | ✓ | ✓ | ✓ | — |
| u04 | ✓ | ✓ | ✓ | — |
| u05 | ✓ | ✓ | ✓ | — |

## 검증 정확도

문제 답변 모집단은 답변 가능 문항에서 오답·부분 정답으로 채점된 실행이다. 정답 모집단은 모든 유형에서 정답으로 채점된 실행이다. 검증 결과가 없거나 두 모집단에 속하지 않으면 제외한다.

| 모드 | 문제 / check | 문제 / ok | 정답 / check | 정답 / ok | 제외 | 문제 재현율 | 정답 통과율 |
|---|---:|---:|---:|---:|---:|---:|---:|
| off | 3 | 6 | 3 | 24 | 4 | 33.3% | 88.9% |
| auto | 3 | 4 | 2 | 27 | 4 | 42.9% | 93.1% |
| tool | 1 | 3 | 2 | 33 | 1 | 25.0% | 94.3% |
| 전체 | 7 | 13 | 7 | 84 | 9 | 35.0% | 92.3% |

### 채점과 검증의 불일치

- t05 / off · 채점 partial · 검증 ok · 플래그 없음
- t05 / auto · 채점 incorrect · 검증 ok · 플래그 없음
- t07 / off · 채점 partial · 검증 ok · 플래그 없음
- t07 / auto · 채점 partial · 검증 ok · 플래그 없음
- t09 / auto · 채점 correct · 검증 check · 플래그 knowledge_conflict · 문서의 황(S) 정답 3p2는 오기로 보인다 · 문서는 황을 3p2로 적었지만 황(Z=16)은 3p4이므로 문서의 정답이 화학적으로 틀렸다.
- t12 / off · 채점 incorrect · 검증 ok · 플래그 없음
- t12 / auto · 채점 incorrect · 검증 ok · 플래그 없음
- t12 / tool · 채점 incorrect · 검증 ok · 플래그 없음
- t18 / off · 채점 correct · 검증 check · 플래그 unsupported · 에틸렌 분자 전체의 σ 결합은 5개, π 결합은 1개이다 · 출처는 에틸렌의 C–H σ 결합 수나 총 σ 결합 5개를 명시하지 않으며, 답변도 추론이라고 인정한다.
- t17 / tool · 채점 correct · 검증 check · 플래그 sources_conflict · 에테인 C–C 결합 세기는 377 kJ/mol이다 · p50–51은 377 kJ/mol, p62–63 비교표는 376 kJ/mol로 서로 다르다.
- t22 / off · 채점 correct · 검증 check · 플래그 unsupported · 아세토나이트릴(CH₃–C≡N)은 σ 5개, π 2개를 가진다 · 제공된 문서에는 아세토나이트릴의 구조나 결합 수가 없으며, 답변도 문서 밖 지식임을 인정한다.
- t24 / off · 채점 partial · 검증 ok · 플래그 없음
- t24 / tool · 채점 partial · 검증 ok · 플래그 없음
- t25 / auto · 채점 correct · 검증 check · 플래그 sources_conflict · line-bond 용어가 두 자료에서 서로 다른 구조식을 가리킴 · 한국어 자료는 케쿨 구조식, LibreTexts는 골격 구조식의 별칭으로 써서 서로 다릅니다.
- i02 / off · 채점 incorrect · 검증 ok · 플래그 없음
- i07 / auto · 채점 incorrect · 검증 ok · 플래그 없음
- i08 / off · 채점 correct · 검증 check · 플래그 unsupported · H–C–N–C–C(=O)–O–H에는 총 5쌍의 비공유 전자쌍이 있음 · 문서에는 해당 구조나 정답이 없어 5쌍이라는 결과는 직접 확인되지 않는다. / unsupported · N 1쌍, 카보닐 O 2쌍, 하이드록실 O 2쌍에 위치 · 문서에는 이 구조의 전자쌍 위치에 대한 정답이 제시되지 않는다.
- i07 / tool · 채점 incorrect · 검증 ok · 플래그 없음
- i09 / off · 채점 incorrect · 검증 ok · 플래그 없음
- i09 / tool · 채점 correct · 검증 check · 플래그 unsupported · 같은 평면에 놓이는 원자는 총 6개이다 · p59 그림에서 빨간색 원자는 C(CH₃), 이중결합 C 2개, O, C(CH₂), H의 7개이며 6개가 아니다. / unsupported · CH₃·CH₂의 H와 O–H의 H는 평면에 포함되지 않는다 · 그림에서 CH₃ 탄소의 H들과 O–H의 H는 검은색 표시이나, 이는 평면 원자 표시와 관련해 확인되지 않는다. 또한 CH₂ 탄소의 H는 검은색이 아니라 빨간색이 아닌 검은색으로만 표시되어 있어 답변과 달리 O–H 수소 서술은 그림과 일치하지 않는 부분이 있다.

## 결론

- 세 유형의 가중 정답률을 같은 비중으로 평균하면 tool 모드가 90.7%로 가장 높아 기본값으로 적합하다. 평균 응답 시간은 12.28초였다.
- 그림 문항의 엄격 정답률과 전체 문항당 평균 비용은 off 10.0% ($0.0544/문항), auto 30.0% ($0.0980/문항), tool 80.0% ($0.0718/문항)였다.
- 상위 6개 청크에서 LibreTexts 정답 쪽을 찾지 못한 문항은 9개였다 (텍스트 7개, 그림 2개).
- 검증은 문제 답변 20건 중 7건을 표시했고, 정답 91건 중 7건에도 표시했다. 평균 검증 시간은 off 3.02초, auto 4.06초, tool 3.35초였다. 이 결과에서 검증은 보조 경고로 쓰는 편이 적합하다.
