# RAG PoC — 설계 문서 (v0.5, 2026-12-12)

> v0.5 변경: 답변 검증 단계 추가 (Claude Sonnet 5.5, effort low).

> v0.4 변경: 수업 제출용 화면을 Streamlit 대신 **Vue 3 + FastAPI**로. 페이지 이미지는 `image_mode: off | auto | tool` 세 가지 — auto는 그림 고르는 규칙 개선, tool은 Claude가 `view_page` 도구로 필요한 페이지를 직접 요청.

> v0.3 변경: 외부 API는 Claude 하나만 쓴다. 임베딩은 Voyage 대신 로컬 모델 `bge-m3`, Voyage 리랭크는 제거(필요 시 M6에서 로컬 리랭커 검토). 질문 영어 변환(선택) 추가.

> v0.2 변경: 샘플 데이터 확정, 텍스트 정리 단계, 페이지 이미지(방법 A), 텍스트 vs 이미지 비교 평가 추가.

## 1. 목표와 범위

**목표:** PDF/Word 문서와 코드/DB 데이터를 넣고, 채팅으로 질문하면 **출처(파일·페이지·라인)를 포함한 답변**을 받는 로컬 PoC. 품질은 **평가 스크립트로 수치화**한다.

| 포함 (PoC) | 제외 (나중에) |
|---|---|
| 채팅 UI (스트리밍 + 출처 표시) | 로그인/권한, 멀티유저 |
| UI 문서 업로드 → 자동 인덱싱 | 클라우드 배포 |
| 하이브리드 검색 (키워드 + 벡터) | 문서 변경 실시간 감지, OCR |
| 평가: 검색 정확도 + 답변 품질 | 에이전트형 다단계 검색 |
| 페이지 이미지를 Claude에 함께 전달 (방법 A) | 그림별 설명문 인덱싱 (방법 B), 멀티모달 임베딩 (방법 C) |
| | 구조식 → SMILES 변환, 유사 구조 검색 |

**성공 기준 (초안):** 골든셋 30~50문항에서 Recall@5 ≥ 0.8, 답변 정답률(LLM 채점) ≥ 0.75, 응답 첫 토큰 < 3초.
**핵심 질문 (v0.2 추가):** 페이지 이미지를 함께 보내면 그림 의존 문항의 정답률이 얼마나 오르고, 비용은 얼마나 느는가?

### 1.1 샘플 데이터

같은 주제(유기화학 1장 구조와 결합, 절 1.1~1.12)의 두 문서를 쓴다. **정답셋 하나로 둘 다 평가**해 PDF 품질이 정답률에 주는 영향도 본다.

| 샘플 | 내용 | 특징 | 사용 범위 |
|---|---|---|---|
| **메인:** `samples/libretexts-ch1/LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf` | LibreTexts *Organic Chemistry I* (Morsch et al.) 1장, 87쪽, 영어 | 텍스트 레이어 깔끔, 절마다 학습목표·핵심용어, 그림 많음 | 출처 표기 후 공유 가능, **비상업 한정** |
| **보조:** `~/Downloads/유기화학_1장_구조와결합.pdf` | 제3자 한국어 정리 노트, 23쪽, 그림 46개 | 한·영 용어 혼용, **줄바꿈·문장 순서 깨짐** | 로컬 테스트 전용 (외부 시연·공유 금지) |

- 메인 샘플 라이선스: 1.0, 1.1, 1.3~1.12절은 CC BY-SA 4.0이고 **1.2절만 CC BY-NC-SA 4.0**이라 묶음 전체를 비상업 용도로만 쓴다. 출처·저자는 `samples/libretexts-ch1/ATTRIBUTION.md`.
- LibreTexts 이용약관에는 AI·LLM 사용을 제한하는 조항이 없다. OpenStax *Organic Chemistry*는 AI 입력에 사전 서면 허가가 필요해 쓰지 않는다.
- **언어 교차 검색 테스트:** 메인 문서는 영어라, 한국어 질문으로 영어 문서를 찾는 성능(다국어 임베딩)을 함께 확인한다. 답변은 한국어.
- 이 샘플로 얻는 수치는 "PDF 파이프라인이 동작한다"는 증거이며, 실제 대상 문서로 재측정한다.

## 2. 아키텍처

```
┌──────────────┐  업로드   ┌───────────────────────── ingest ─────────────────────────┐
│ Vue 3 UI     │─────────▶│ Loader → Chunker → Embedder(bge-m3) → SQLite 저장       │
│  ⇅ FastAPI   │          └──────────────────────────────────────────────────────────┘
│  - 업로드    │  질문    ┌───────────────────────── query ──────────────────────────┐
│  - 문서 목록 │─────────▶│ Hybrid Retriever (FTS5 BM25 + sqlite-vec) → RRF 병합      │
└──────▲───────┘          │   → 상위 6개 → Prompt 조립      → Claude(스트리밍+인용)  │
       │  답변+출처       └──────────────────────────────────────────────────────────┘
       └──────────────────────────────────────────────────────────────────────────────
                          eval/ : 골든셋 → 검색 지표 + LLM 채점 → 리포트
```

단일 Python 프로세스, 단일 SQLite 파일(`data/rag.db`). 외부 API는 Claude 하나뿐. 임베딩은 내 컴퓨터에서 로컬 모델로 처리.

## 3. 기술 스택

| 영역 | 선택 | 이유 |
|---|---|---|
| 런타임/패키지 | Python 3.12, `uv` | 빠른 설치, lockfile |
| 저장소 | SQLite + **FTS5**(키워드) + **sqlite-vec**(벡터) | 파일 하나로 끝, 서버 불필요 |
| 생성 LLM | Claude **`claude-opus-5-5`** (Anthropic SDK `anthropic`) | 기본 모델. 비용 줄일 땐 설정으로 `claude-sonnet-5-5` |
| 임베딩 | 로컬 **`BAAI/bge-m3`** (sentence-transformers, 1024차원) | 키 불필요·무료, 다국어(한국어 질문 → 영어 문서), 문서가 외부로 나가지 않음. 첫 실행 시 모델 약 2GB 다운로드 |
| 질문 영어 변환(선택) | `claude-haiku-5-5` | 한국어 질문에 영어 키워드를 붙여 BM25 보강, 플래그로 on/off |
| 리랭크 | 없음 (M6에서 로컬 `bge-reranker-v2-m3` 검토) | |
| PDF | `pymupdf` | 페이지 번호 보존, 빠름, 페이지 → PNG 렌더링 |
| Word | `python-docx` | 제목 계층(Heading) 추출 |
| 코드 | 언어별 분할 (`tree-sitter` 또는 정규식 폴백) | 함수/클래스 단위 청크 |
| DB 데이터 | `sqlalchemy` 리플렉션 | 스키마 + 샘플 행을 텍스트화 |
| API 서버 | FastAPI + uvicorn, 답변은 SSE 스트리밍 | Python 핵심 코드를 그대로 호출 |
| UI | Vue 3 + Vite + TypeScript | 수업 제출용 화면, 출처·페이지 그림을 자유롭게 표시. 빌드 결과를 FastAPI가 같이 서빙 → 명령 하나로 데모 |
| 평가 | 자체 스크립트 + Claude 채점(`claude-haiku-5-5`) | 의존성 최소 |

> 임베딩 모델을 바꾸면 벡터 차원이 바뀌므로 **전체 재인덱싱**이 필요하다. 모델명·차원을 `meta` 테이블에 기록하고 불일치 시 경고.

## 4. 디렉터리 구조

```
rag-poc/
├── pyproject.toml
├── .env.example            # ANTHROPIC_API_KEY
├── config.yaml             # 모델명, 청크 크기, top_k, images·query_translate on/off
├── data/                   # rag.db, uploads/ (git 제외)
├── src/rag/
│   ├── config.py
│   ├── db.py               # 스키마 생성, sqlite-vec 로드
│   ├── loaders/            # pdf.py, docx.py, code.py, database.py
│   ├── chunking.py
│   ├── embed.py            # bge-m3 로컬 임베딩 (FakeEmbedder 포함)
│   ├── ingest.py           # 파이프라인 + 해시 기반 중복 스킵
│   ├── retrieve.py         # BM25, 벡터, RRF, 질문 영어 변환
│   ├── generate.py         # 프롬프트 조립, Claude 스트리밍, 인용 파싱
│   └── cli.py              # ingest / ask / eval 명령
├── src/rag/api.py          # FastAPI: /api/ask(SSE), 문서 업로드·목록·삭제, 페이지 PNG, 검색
├── web/                    # Vue 3 + Vite + TS (빌드 결과 web/dist를 FastAPI가 서빙)
├── eval/
│   ├── golden.jsonl
│   ├── run_eval.py
│   └── reports/
└── tests/
```

## 5. 데이터 모델 (SQLite)

```sql
CREATE TABLE documents (
  id INTEGER PRIMARY KEY,
  source_path TEXT NOT NULL,
  source_type TEXT NOT NULL CHECK (source_type IN ('pdf','docx','code','db')),
  title TEXT,
  sha256 TEXT NOT NULL UNIQUE,        -- 같은 파일 재업로드 시 스킵
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE chunks (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ord INTEGER NOT NULL,               -- 문서 내 순서
  text TEXT NOT NULL,
  locator TEXT NOT NULL,              -- JSON: {"page":3} | {"heading":"2.1 설치"} | {"file":"a.py","lines":[10,42],"symbol":"Foo.bar"} | {"table":"orders"}
  token_count INTEGER
);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
  text, content='chunks', content_rowid='id', tokenize='trigram'   -- 한국어 대응: trigram
);

CREATE VIRTUAL TABLE chunks_vec USING vec0(
  chunk_id INTEGER PRIMARY KEY,
  embedding FLOAT[1024]               -- bge-m3 차원
);

CREATE TABLE page_images (           -- v0.2: 방법 A
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  page INTEGER NOT NULL,
  path TEXT NOT NULL,                 -- data/pages/<doc_id>/<page>.png
  has_figures INTEGER NOT NULL,       -- 페이지에 이미지 객체가 있으면 1
  PRIMARY KEY (document_id, page)
);

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);  -- embed_model, embed_dim, schema_version
```

- 한국어는 FTS5 기본 토크나이저로 잘 안 잘리므로 **`trigram`** 사용 (3글자 미만 검색어는 벡터 검색에 의존).
- `chunks_fts`는 트리거로 `chunks`와 동기화.

## 6. 인덱싱 파이프라인

| 소스 | 로더 동작 | 청크 전략 | locator |
|---|---|---|---|
| PDF | 페이지별 텍스트 추출 + **텍스트 정리** + 페이지 PNG 저장 | 절 제목(1.1, 1.2…) 경계 우선, ~500토큰, 오버랩 15% | 페이지, 절 |
| DOCX | Heading 계층 추적 | 섹션 경계 우선, 초과 시 문단 분할. 청크 앞에 `[제목 경로]` 붙임 | 헤딩 경로 |
| 코드 | 확장자로 언어 판별 | 함수/클래스 단위, 너무 크면 라인 분할. 앞에 `파일경로 + 심볼명` 붙임 | 파일, 라인, 심볼 |
| DB | 연결 문자열로 리플렉션 | 테이블당 1청크(스키마+컬럼 설명) + 샘플 N행 청크 | 테이블 |

**텍스트 정리 (v0.2):** 샘플 PDF에서 확인된 문제를 처리한다.
- 한글 음절 사이 줄바꿈 제거(`원\n리` → `원리`), 조사 앞 줄바꿈 이어붙이기.
- 고립된 구두점 줄(`.`) 앞 줄에 붙이기, 반복 머리말·꼬리말(`1장. 구조와 결합 … 2`) 제거.
- `pymupdf`의 블록 좌표 기반 정렬(`sort=True`)로 문장 순서 복원 시도. 그래도 깨진 페이지는 방법 A(페이지 이미지)가 보완한다.
- 정리 전후 텍스트를 `data/debug/`에 남겨 비교 가능하게 한다.

**페이지 이미지 (v0.2):** PDF 각 페이지를 150dpi PNG로 렌더링해 `page_images`에 기록.

흐름: `sha256 확인 → 로드 → 청크 → bge-m3 로컬 임베딩(배치, 정규화) → 트랜잭션으로 documents/chunks/vec 일괄 저장`.
실패 시 문서 단위 롤백. 스캔 PDF(텍스트 없음)는 경고만 남기고 스킵 (OCR은 범위 밖).

## 7. 검색

1. 질문 임베딩 (`input_type="query"`, 질문에 코드 냄새가 나면 code 모델도 병행 — PoC에선 둘 다 돌리고 병합).
2. **BM25** (FTS5 `bm25()`) top 20 + **벡터** (sqlite-vec KNN) top 20.
3. **RRF 병합** `score = Σ 1/(60 + rank)` → top 20.
4. RRF 상위 **top 6** 최종. (선택) `query_translate: on`이면 1단계 전에 Haiku가 질문에 영어 키워드를 덧붙인다.
5. 같은 문서의 인접 청크는 합쳐서 문맥 보강 (최대 토큰 예산 내).

전부 `config.yaml`에서 조정: `bm25_k`, `vec_k`, `final_k`, `query_translate: on|off`.

## 8. 답변 생성 (Claude)

- `client.messages.stream(...)` + `get_final_message()`; UI엔 텍스트 델타를 바로 흘림.
- 모델 `claude-opus-5-5`, `thinking: {type: "adaptive"}`, `output_config: {effort: "medium"}` (명시), `max_tokens: 16000`.
- 거절 대비: `fallbacks: "default"` + beta `server-side-fallback-2026-07-01`. `stop_reason == "refusal"`이면 UI에 안내 문구.
- **인용:** 검색된 각 청크를 `document` 블록(`source.type="text"`, `title`= 파일명+locator, `citations: {enabled: true}`)으로 넣는다 → 응답의 `citations`로 출처 각주 자동 생성. (인용은 구조화 출력과 함께 못 쓰니 자유 텍스트로 답변.)
- **프롬프트 캐싱:** 시스템 프롬프트는 고정 문자열로 두고 `cache_control` 적용. 질문마다 바뀌는 문서 블록은 그 뒤.
- 시스템 프롬프트 핵심: "제공된 문서에 근거해서만 답한다. 근거가 없으면 모른다고 말한다. 한국어로 답한다."
- **페이지 이미지 — `image_mode: off | auto | tool` (v0.4):**
  - `auto` (기본, 규칙 개선): 청크 하나당 그림 최대 1장을 여러 청크에 나눠 배정해 최대 `image_pages`(3)장. 청크가 여러 쪽에 걸치면 그 안에서 질문 단어와 가장 많이 겹치고 `has_figures=1`인 쪽을 고른다. (M2 결과: 1등 청크가 3장을 독차지해 정답 그림이 빠졌던 문제를 고침.)
  - `tool` (Claude가 직접 요청): 처음엔 그림 없이 텍스트 청크만 보내고, `view_page(file, page)` 도구를 준다. Claude가 본문을 읽고 필요한 쪽을 요청하면 그 PNG를 `tool_result`로 돌려준다. 질문당 최대 3쪽. 호출이 늘어 느려지는 대신 정확할 것으로 기대 → M5에서 auto와 수치 비교.
  - 공통: 시스템 프롬프트에 "그림을 근거로 쓸 땐 페이지 번호를 밝힌다" 추가. 페이지당 약 1~2천 입력 토큰 증가 → usage로 실측. `config.yaml`의 `image_mode`로 전환(기존 `images: on|off`는 `auto|off`로 읽음).
- **도구 루프 주의:** 응답 `content`를 통째로(thinking 블록 포함, 수정 없이) 이력에 붙인다. `tool_choice`는 `auto`만(Opus 5.5는 강제 지정이 400). 스트리밍이므로 도구에 `eager_input_streaming: true`를 켜고, 도구 입력은 실행 전에 직접 검증한다. `stop_reason`이 `refusal`/`max_tokens`면 도구를 실행하지 않는다.
- **답변 검증 (v0.5, `verify: on|off`, 기본 on):** 답변 스트리밍이 끝난 뒤 `claude-sonnet-5-5`(effort `low`, 구조화 출력)가 답변을 주장 단위로 나눠 판정한다 — 근거 있음 / 근거 없음 / 출처끼리 다름 / 일반 지식과 다름. 입력은 답변 모델이 받은 청크와 보낸·본 페이지 그림 그대로. 답변은 고치지 않고 표시만 한다. 첫 글자 시간에는 영향이 없고, 끝난 뒤 몇 초가 더 든다(실측 예정). Haiku 대신 Sonnet을 쓰는 이유: '일반 지식과 다름' 판정은 모델 지식에 기대므로.
- 대화 이력: 최근 N턴만 유지. 후속 질문은 직전 대화를 붙여 검색 쿼리 재작성(Haiku로 1회 호출) — v0.2로 미뤄도 됨.

## 9. UI (Vue 3 + FastAPI)

**API (FastAPI, `uv run rag serve` → http://localhost:8000)**
- `POST /api/ask` → SSE 이벤트: `hits`(검색 결과·점수) → `page_view`(tool 모드에서 Claude가 요청한 쪽) → `text`(답변 조각) → `citations` → `usage` → `done` / `error`.
- `GET /api/search?q=` 검색만, `GET/POST/DELETE /api/documents` 문서 목록·업로드(PDF)·삭제, `GET /api/pages/{doc_id}/{page}` 페이지 PNG, `GET /api/health`.
- 키는 서버에서만 쓴다. 브라우저로 키가 가지 않는다.

**화면 (Vue)**
- **왼쪽:** 문서 목록(쪽수·청크 수·인덱싱 상태), PDF 업로드(드래그 앤 드롭), 설정 — 이미지 모드(off/auto/tool), 질문 영어 변환, 상위 k.
- **가운데:** 채팅. 답변이 글자 단위로 흐르고, 문장 끝 `[1]` 각주를 누르면 오른쪽에 해당 출처가 열린다.
- **오른쪽:** 출처 패널 — 파일·쪽·절, 인용 원문, **해당 페이지 그림(클릭 시 확대)**. tool 모드에서는 "Claude가 p73을 열어봄" 표시.
- **디버그 탭:** 검색 청크와 BM25/벡터/RRF 순위, 토큰·캐시·이미지 수·첫 글자까지 시간.
- 예시 질문 버튼(골든셋에서 3~4개)으로 시연을 바로 시작.

## 10. 평가

**골든셋** `eval/golden.jsonl` (30~50문항, 문서 유형별 고르게):
```json
{"id":"q01","question":"환불 가능 기간은?","expected_answer":"구매 후 14일","expected_sources":[{"doc":"policy.pdf","page":3}],"type":"pdf"}
```
- 처음엔 사람이 10개 작성 + Claude로 문서에서 후보 질문 생성 후 사람이 검수해 채움.
- "문서에 없는 질문" 5개 포함 → 모른다고 답하는지 확인.
- **그림 의존 문항 10개 포함** (`"needs_image": true`), 예: "ethylene의 π 결합은 어떤 오비탈이 겹쳐 생기나?"

**이미지 모드 비교 (핵심 실험):** 같은 골든셋을 `image_mode: off` / `auto` / `tool`로 세 번 돌려, 문항 유형(텍스트 / 그림 의존 / 무응답)별 정답률과 문항당 토큰·비용·지연을 나란히 리포트한다.

**지표**
| 단계 | 지표 | 방법 |
|---|---|---|
| 검색 | Recall@k, MRR | expected_sources와 결과 locator 매칭 (LLM 불필요, 무료) |
| 답변 | 정답성 (0/1) | `claude-haiku-5-5`가 expected_answer 대비 채점, 구조화 출력(JSON) |
| 답변 | 근거성 | 답변 주장이 인용 청크에 있는지 채점 |
| 답변 | 무응답 정확도 | 없는 질문에 "모름" 답했는지 |
| 운영 | 지연, 토큰/비용 | usage 기록 |

`uv run rag eval --config config.yaml` → `eval/reports/<날짜>.md` (지표 표 + 실패 문항 목록). 설정(청크 크기, k, 이미지, 질문 영어 변환)을 바꿔가며 비교하는 것이 PoC의 핵심 산출물.

## 11. 설정·보안

- 키는 `.env`(git 제외). Claude는 `ant auth login` 또는 `ANTHROPIC_API_KEY`. 다른 키는 없다.
- **검색된 청크와 페이지 이미지는 Claude API로 전송됨** → 민감 문서라면 사전 확인 필요. 임베딩은 로컬이라 인덱싱 단계에서는 외부 전송이 없다.
- DB 로더는 **읽기 전용 계정** 사용 권장.

## 12. 구현 마일스톤

| 단계 | 내용 | 완료 기준 |
|---|---|---|
| M1 | 프로젝트 골격, DB 스키마, PDF 로더 + 텍스트 정리 + 페이지 PNG, 인덱싱 CLI | 샘플 PDF 인덱싱, 정리 전후 텍스트 비교 |
| M2 | 하이브리드 검색 + CLI 질의응답(스트리밍, 인용) | `rag ask "..."`에 출처 포함 답변 |
| M3 | 페이지 이미지 전달 (auto 규칙 개선 + tool 모드) | i01·i04가 auto 또는 tool에서 정답 |
| M4 | FastAPI(SSE) + Vue 3 UI (채팅·업로드·출처·페이지 그림·디버그) | `rag serve` 하나로 브라우저 데모 |
| M5 | 평가 스크립트 + 골든셋 + 이미지 off/auto/tool 비교 리포트 | 기준선 수치 + 이미지 효과·비용·속도 수치 |
| M6 | DOCX·코드/DB 로더, 로컬 리랭커·그림 설명문(방법 B) 검토, 튜닝 | 설정 비교 리포트 2개 이상 |

## 13. 열린 질문

1. 실제 대상 문서는 무엇이고 규모는? (수천 페이지 이하면 이 설계 그대로 충분)
2. 1장으로 검증 후 LibreTexts 2장 이후를 추가할 것인가? (장마다 라이선스 확인 필요)
3. 코드 저장소 언어와 DB 종류(PostgreSQL/MySQL/SQLite)?
4. 문서를 Claude API로 보내도 되는 데이터인가?
5. 골든셋 질문을 만들어 줄 도메인 담당자가 있는가?
