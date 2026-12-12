# 문서 탐구실

유기화학 PDF를 검색하고, 본문과 페이지 그림에 근거한 한국어 답변을 생성하는 수업용 RAG 프로젝트입니다. Vue 화면에서 근거 문장과 PDF를 확인하고, 디버그 탭에서 검색 순위와 모델 사용량을 볼 수 있습니다.

## 준비

- Python 3.12를 설치할 수 있는 [uv](https://docs.astral.sh/uv/)
- Node.js 20.19 이상 및 npm
- Claude 인증 정보. `ant auth login`을 실행하거나 프로젝트 루트의 `.env`에 `ANTHROPIC_API_KEY`를 설정합니다.

프로젝트 루트에서 아래 명령을 실행합니다.

```sh
uv sync
(cd web && npm install && npm run build)
uv run rag ingest samples/libretexts-ch1/LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf
uv run rag serve
```

브라우저에서 <http://localhost:8000>을 엽니다. 처음 색인할 때 bge-m3 모델 가중치를 내려받습니다. PDF는 화면에서도 추가할 수 있습니다.

## 개발

```sh
# 첫 번째 터미널에서
uv run rag serve --reload

# 두 번째 터미널에서
cd web
npm run dev
```

<http://localhost:5173>에서 Vite 화면을 엽니다. 개발 서버가 `/api` 요청을 FastAPI로 전달합니다. 포트 변경은 `uv run rag serve --port 8001`을 사용하고, Vite와 함께 쓸 때는 프록시 대상도 맞춥니다.

## CLI

```sh
uv run rag stats
uv run rag search "메테인의 결합각은?"
uv run rag ask "1.11절 O₂ 다이어그램의 홀전자는 몇 개인가?" --image-mode tool
uv run rag ask "아세틸렌의 삼중결합 길이는?" --image-mode off --k 6 --show-chunks
uv run rag ask "메테인의 결합각은?" --translate on
uv run pytest -q
```

이미지 모드는 `off`(본문만), `auto`(검색 결과에서 그림 페이지 자동 선택, 기본값), `tool`(Claude가 페이지 요청)입니다. `--images on|off`도 호환됩니다. `uv run rag reset --yes`는 색인, 업로드 및 검증 기록을 포함한 `data/`를 삭제합니다.

## 샘플 라이선스

LibreTexts 1장의 각 절은 CC BY-SA 4.0이며 §1.2에는 CC BY-NC-SA 4.0이 적용됩니다. §1.2가 포함된 이 샘플 묶음은 비상업 용도로 사용합니다. 출처 표시와 동일조건변경허락 의무의 상세 내용은 [샘플 저작자 표시](samples/libretexts-ch1/ATTRIBUTION.md)를 참고하세요.
