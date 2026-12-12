"""Build the submission document (examples with sources + evaluation summary) as HTML.

Usage: uv run python eval/make_examples_pdf.py <report_dir> <out.html> [share_link]
The HTML embeds page images, so it can be printed to PDF on its own.
"""
import base64
import html
import json
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from io import BytesIO
from pathlib import Path

from markdown_it import MarkdownIt
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
LT = "LibreTexts_OrgChemI_ch1_Structure_and_Bonding.pdf"
MODES = ["off", "auto", "tool"]
MODE_KO = {"off": "이미지 끄기", "auto": "자동 (규칙으로 그림 선택)", "tool": "도구 (Claude가 페이지 요청)"}
TYPE_KO = {"text": "텍스트 문항", "image": "그림 문항", "unanswerable": "문서에 없는 문항"}
VERDICT_KO = {"correct": "정답", "partial": "부분 정답", "incorrect": "오답", "abstained": "답변 보류"}
CLAIM_KO = {"supported": "근거 있음", "unsupported": "근거 없음",
            "sources_conflict": "출처끼리 다름", "knowledge_conflict": "일반 지식과 다름"}
# USD per million tokens: input, output, cache write, cache read.
PRICES = {"answer": (4, 20, 5, 0.20), "verification": (2, 10, 2.5, 0.10), "judge": (2, 10, 2.5, 0.10)}
md = MarkdownIt("commonmark", {"html": False}).enable("table")


def qtype(run):
    return {"t": "text", "i": "image", "u": "unanswerable"}[run["id"][0]]


def cost(usage, parts=("answer", "verification")):
    total = 0.0
    for part in parts:
        u = usage.get(part) or {}
        pin, pout, pw, pr = PRICES[part]
        total += (u.get("input_tokens", 0) * pin + u.get("output_tokens", 0) * pout
                  + u.get("cache_creation_input_tokens", 0) * pw
                  + u.get("cache_read_input_tokens", 0) * pr) / 1e6
    return total


def page_png(conn, file, page, width=620):
    row = conn.execute(
        "SELECT p.path FROM page_images p JOIN documents d ON d.id = p.document_id "
        "WHERE d.source_path LIKE ? AND p.page = ?", (f"%{file}", page)).fetchone()
    if not row:
        return None
    path = Path(row[0]) if Path(row[0]).is_absolute() else ROOT / row[0]
    with Image.open(path) as im:
        im.thumbnail((width, width * 1.4))
        buf = BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def with_markers(answer, citations):
    """Insert [n] after the sentence that each citation offset falls in (same rule as the web UI)."""
    marks = defaultdict(list)
    for c in citations:
        for off in c.get("offsets", []):
            prefix = answer[:off].rstrip()
            if re.search(r"[.!?。！？][*_~\"'”’)]*$", prefix):
                end = len(prefix)
            else:
                m = re.search(r"(?:[가-힣\d)]|[a-z]{2})[.!?。！？]+[*_~\"'”’)]*(?=\s|$)|\n", answer[off:], re.I)
                end = len(answer) if not m else off + (m.start() if m.group(0) == "\n" else m.end())
            if c["number"] not in marks[end]:
                marks[end].append(c["number"])
    out, start = "", 0
    for end in sorted(marks):
        out += answer[start:end] + "".join(f" <sup>[{n}]</sup>" for n in marks[end])
        start = end
    return out + answer[start:]


def render_answer(run):
    text = with_markers(run["answer"], run.get("citations", []))
    # markdown-it escapes HTML; restore only our own <sup> markers.
    rendered = md.render(text)
    return re.sub(r"&lt;sup&gt;\[(\d+)\]&lt;/sup&gt;", r"<sup>[\1]</sup>", rendered)


def lt_only(run):
    cites = run.get("citations", [])
    return all(c["file"] == LT for c in cites) and all(p.get("file") == LT for p in run.get("pages", []))


EXAMPLES = [
    ("t21", "tool", "텍스트 질문 — 수치 비교와 출처"),
    ("i04", "off", "그림 질문 ① 이미지 없이 답하면"),
    ("i04", "tool", "그림 질문 ② 같은 질문, Claude가 필요한 페이지를 직접 요청"),
    ("i02", "tool", "그림 질문 — 선 구조식 읽기"),
    ("i06", "tool", "그림 질문 — 루이스 점 기호 읽기"),
    ("u02", "tool", "문서에 없는 질문 — 지어내지 않기"),
]


def pick(runs, golden):
    """The fixed example list; every example cites the open-licensed LibreTexts text only."""
    by = {(r["id"], r["mode"]): r for r in runs if not r.get("error")}
    chosen = []
    for qid, mode, title in EXAMPLES:
        r = by.get((qid, mode))
        if r and lt_only(r):
            chosen.append((title, r))
        else:
            print("skipped", qid, mode)
    return chosen


def mode_table(runs):
    rows = []
    for mode in MODES:
        rs = [r for r in runs if r["mode"] == mode and not r.get("error")]
        if not rs:
            continue
        cells = []
        for t in ("text", "image", "unanswerable"):
            g = [r["grade"]["verdict"] for r in rs if qtype(r) == t]
            ok = sum(v == "correct" for v in g)
            part = sum(v == "partial" for v in g)
            cells.append(f"{ok}/{len(g)}" + (f" <small>(+부분 {part})</small>" if part else ""))
        ttft = [r["ttft"] for r in rs if r.get("ttft")]
        total = [r["total_time"] for r in rs if r.get("total_time")]
        c = [cost(r["usage"]) for r in rs]
        rows.append((mode, cells, statistics.mean(ttft), statistics.mean(total), statistics.mean(c),
                     sum(1 for r in runs if r["mode"] == mode and r.get("error"))))
    return rows


def verifier_table(runs):
    """Same rule as the evaluation report: problems = incorrect or partial, abstentions left out."""
    t = defaultdict(int)
    for r in runs:
        verdict = r["grade"]["verdict"]
        if r.get("error") or verdict == "abstained":
            continue
        v = (r.get("verification") or {}).get("overall")
        t[("good" if verdict == "correct" else "bad", v)] += 1
    return t


def build(report_dir, out, share):
    runs = [json.loads(l) for l in open(report_dir / "runs.jsonl", encoding="utf-8") if l.strip()]
    golden = {g["id"]: g for g in map(json.loads, open(ROOT / "eval/golden.jsonl", encoding="utf-8"))}
    retrieval = json.load(open(report_dir / "retrieval.json", encoding="utf-8"))["metrics"]
    conn = sqlite3.connect(ROOT / "data/rag.db")
    e = html.escape

    examples = []
    for n, (title, r) in enumerate(pick(runs, golden), 1):
        g = golden[r["id"]]
        cites = []
        for c in r.get("citations", [])[:4]:
            img = page_png(conn, c["file"], c["page"], 360)
            pages = c["pages"][0] if c["pages"][0] == c["pages"][1] else f'{c["pages"][0]}–{c["pages"][1]}'
            cites.append(f'''<div class="cite"><div><b>[{c["number"]}]</b> LibreTexts 1장 p{pages} · §{e(str(c.get("section") or ""))}
<blockquote>{e(c["text"][:420])}{"…" if len(c["text"]) > 420 else ""}</blockquote></div>
{f'<img src="{img}" alt="p{c["page"]}">' if img else ""}</div>''')
        viewed = ""
        if r.get("pages"):
            items = []
            for p in r["pages"][:2]:
                img = page_png(conn, p["file"], p["page"], 520)
                how = "Claude가 view_page 도구로 요청" if p.get("mode") == "tool" else "검색 결과에서 자동 선택"
                items.append(f'<figure>{f"<img src={chr(34)}{img}{chr(34)}>" if img else ""}<figcaption>p{p["page"]} · {how}</figcaption></figure>')
            viewed = f'<h4>Claude에 보낸 페이지 그림</h4><div class="viewed">{"".join(items)}</div>'
        v = r.get("verification") or {}
        claims = "".join(
            f'<li class="{c["verdict"]}"><b>{CLAIM_KO[c["verdict"]]}</b> · {e(c["text"])}'
            + (f' <small>— {e(c["reason"])}</small>' if c.get("reason") else "") + "</li>"
            for c in v.get("claims", []))
        vhead = ("✓ 모든 주장에 근거 있음" if v.get("overall") == "ok" else "⚠ 확인 필요 항목 있음") if v.get("status") == "done" else "검증 실패"
        examples.append(f'''<section class="example">
<div class="eyebrow">예시 {n} · {e(title)}</div>
<h2>{e(g["question"])}</h2>
<div class="meta">문항 {r["id"]} · 이미지 모드: {MODE_KO[r["mode"]]} · 첫 글자 {r["ttft"]:.1f}초 · 전체 {r["total_time"]:.1f}초 (검증 포함) · 채점: <b>{VERDICT_KO[r["grade"]["verdict"]]}</b></div>
<h4>답변</h4><div class="answer">{render_answer(r)}</div>
<h4>출처</h4>{"".join(cites) or '<p class="muted">인용 없음 (문서에 근거가 없다고 답함)</p>'}
{viewed}
<h4>답변 검증 (Claude Sonnet 5.5) — {vhead}</h4><ul class="claims">{claims}</ul>
<div class="expected"><b>정답셋 기대 답:</b> {e(g["expected_answer"])}<br><b>채점 근거:</b> {e(r["grade"]["reason"])}</div>
</section>''')

    rows = mode_table(runs)
    total_cost = sum(cost(r["usage"], ("answer", "verification", "judge")) for r in runs)
    mode_rows = "".join(
        f'<tr><td><b>{MODE_KO[m]}</b></td>{"".join(f"<td>{c}</td>" for c in cells)}'
        f"<td>{tt:.1f}초</td><td>{to:.1f}초</td><td>${co:.3f}</td></tr>"
        for m, cells, tt, to, co, err in rows)
    errors = sum(1 for r in runs if r.get("error"))
    ret_rows = "".join(
        f'<tr><td>{TYPE_KO.get(k, "전체") if k != "overall" else "전체"}</td><td>{m["n"]}</td>'
        f'<td>{m["recall@1"]:.0%}</td><td>{m["recall@3"]:.0%}</td><td>{m["recall@6"]:.0%}</td><td>{m["mrr"]:.2f}</td></tr>'
        for k, m in retrieval.items())
    vt = verifier_table(runs)
    bad = vt[("bad", "check")] + vt[("bad", "ok")]
    good = vt[("good", "check")] + vt[("good", "ok")]
    n_runs = len(runs)

    doc = f'''<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>유기화학 PDF 질의응답 에이전트 — 예시 답변과 출처</title>
<style>
@page {{ size: A4; margin: 16mm 15mm 16mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; color: #1d2b25; font-size: 10.2pt; line-height: 1.6; margin: 0; }}
h1 {{ font-size: 23pt; line-height: 1.25; margin: 0 0 6px; letter-spacing: -0.02em; }}
h2 {{ font-size: 14pt; line-height: 1.4; margin: 4px 0 6px; }}
h3 {{ font-size: 12pt; margin: 18px 0 6px; }}
h4 {{ font-size: 9.5pt; color: #2f6b52; margin: 14px 0 5px; text-transform: none; }}
section {{ page-break-before: always; }}
section.cover {{ page-break-before: avoid; }}
.eyebrow {{ color: #2f6b52; font-weight: 700; font-size: 9pt; }}
.meta, .muted, small {{ color: #5d6f66; font-size: 8.6pt; }}
.lead {{ font-size: 11pt; color: #33463d; }}
.link {{ background: #eef5ef; border: 1px solid #cfe1d3; border-radius: 8px; padding: 10px 12px; margin: 14px 0; word-break: break-all; font-size: 9pt; }}
.answer {{ border-left: 3px solid #2f6b52; padding: 2px 0 2px 12px; }}
.answer p {{ margin: 4px 0; }} .answer ul {{ margin: 4px 0; padding-left: 20px; }}
.answer table, table {{ border-collapse: collapse; margin: 6px 0; }}
td, th {{ border: 1px solid #cdd8d1; padding: 4px 8px; text-align: left; vertical-align: top; font-size: 9pt; }}
th {{ background: #f1f5f1; }}
sup {{ color: #2f6b52; font-weight: 700; font-size: 7.5pt; }}
.cite {{ display: flex; gap: 12px; align-items: flex-start; border: 1px solid #dbe4de; border-radius: 8px; padding: 8px 10px; margin: 6px 0; page-break-inside: avoid; }}
.cite > div {{ flex: 1; font-size: 9pt; }}
.cite img {{ width: 120px; border: 1px solid #ccd6cf; }}
blockquote {{ margin: 4px 0 0; padding-left: 8px; border-left: 2px solid #abc1ae; color: #3d554b; font-size: 8.6pt; }}
.viewed {{ display: flex; gap: 12px; }} .viewed figure {{ margin: 0; flex: 1; page-break-inside: avoid; }}
.viewed img {{ width: 100%; max-height: 330px; object-fit: contain; border: 1px solid #ccd6cf; }}
figcaption {{ font-size: 8pt; color: #5d6f66; }}
.claims {{ margin: 0; padding-left: 18px; font-size: 9pt; }} .claims li.supported b {{ color: #2f6b52; }}
.claims li:not(.supported) b {{ color: #a45e28; }}
.expected {{ background: #f7f8f4; border-radius: 8px; padding: 8px 10px; margin-top: 12px; font-size: 8.8pt; }}
.flow {{ width: 100%; margin: 10px 0; }}
.grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px 16px; }}
.grid div {{ border: 1px solid #dbe4de; border-radius: 8px; padding: 8px 10px; font-size: 9pt; }}
</style></head><body>
<section class="cover">
<div class="eyebrow">수업 제출 · 에이전트 프로토타입</div>
<h1>유기화학 PDF 질의응답 에이전트<br><span style="font-size:15pt;color:#2f6b52">예시 답변과 출처</span></h1>
<p class="lead">유기화학 교재 PDF에 한국어로 질문하면, 관련 쪽을 찾아 근거를 인용해 답하는 RAG 에이전트입니다. 그림이 필요한 질문에서는 Claude가 스스로 필요한 페이지 그림을 요청해 읽고, 답이 끝나면 별도 모델이 주장마다 근거를 다시 확인합니다.</p>
<h3>프로토타입 링크</h3>
<div class="link">{e(share) if share else "https://chemistry.manabu-labs.com"}<br><small>링크로 열면 120일간 로그인이 유지됩니다. 검색엔진에는 노출되지 않도록 막혀 있습니다.</small></div>
<h3>사용 방법</h3>
<ol><li>가운데 예시 질문을 누르거나 직접 질문을 입력합니다.</li>
<li>답변의 <b>[1]</b> 각주를 누르면 오른쪽에 교재 원문과 해당 페이지 그림이 열립니다.</li>
<li>왼쪽 <b>페이지 이미지 → 도구</b>를 고르고 그림 질문(예: O₂ 분자 오비탈 다이어그램)을 하면, Claude가 어떤 쪽을 열어 보는지 표시됩니다.</li>
<li>답변 아래 <b>✓ 근거 확인됨 / ⚠ 확인 필요</b>를 누르면 검증 결과를 볼 수 있습니다. 디버그 탭에는 검색 순위와 토큰 사용량이 나옵니다.</li></ol>
<h3>동작 흐름</h3>
<svg class="flow" viewBox="0 0 700 150" font-family="Apple SD Gothic Neo, sans-serif" font-size="11">
<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10z" fill="#2f6b52"/></marker></defs>
<g fill="#eef5ef" stroke="#2f6b52" stroke-width="1.5">
<rect x="5" y="45" width="95" height="56" rx="8"/><rect x="125" y="45" width="120" height="56" rx="8"/><rect x="270" y="45" width="135" height="56" rx="8"/>
<rect x="430" y="45" width="125" height="56" rx="8"/><rect x="580" y="45" width="115" height="56" rx="8"/></g>
<g text-anchor="middle" fill="#1d2b25"><text x="52" y="70" font-weight="700">질문</text><text x="52" y="86">한국어</text>
<text x="185" y="70" font-weight="700">하이브리드 검색</text><text x="185" y="86">키워드 + 벡터(bge-m3)</text>
<text x="337" y="70" font-weight="700">Claude Opus 5.5</text><text x="337" y="86">인용 달린 답변 생성</text>
<text x="492" y="70" font-weight="700">답변 검증</text><text x="492" y="86">Claude Sonnet 5.5</text>
<text x="637" y="70" font-weight="700">화면</text><text x="637" y="86">각주 · 페이지 그림</text>
<text x="337" y="135" fill="#a45e28">↺ 그림이 필요하면 view_page 도구로 쪽 요청 (최대 3쪽)</text></g>
<g stroke="#2f6b52" stroke-width="1.5" marker-end="url(#a)"><line x1="100" y1="73" x2="123" y2="73"/><line x1="245" y1="73" x2="268" y2="73"/><line x1="405" y1="73" x2="428" y2="73"/><line x1="555" y1="73" x2="578" y2="73"/></g>
<path d="M300 101 C 300 125, 375 125, 375 103" fill="none" stroke="#a45e28" stroke-width="1.5" marker-end="url(#a)"/>
</svg>
<div class="grid">
<div><b>문서</b><br>프로토타입: PDF 22개(약 1,050쪽, 청크 1,076개) — LibreTexts 『Organic Chemistry I』 1장, 유기화학 정리 노트 1~20장, 환경화학 교재. 평가와 아래 예시는 LibreTexts 1장 + 정리 노트 1장(청크 113개) 기준.</div>
<div><b>저장소</b><br>SQLite 하나에 FTS5(키워드)와 sqlite-vec(벡터), 페이지 PNG를 함께 저장.</div>
<div><b>화면 · 서버</b><br>Vue 3 + FastAPI, AWS EC2 (서울), HTTPS.</div>
<div><b>코드</b><br>github.com/pokohen/chemistry-rag</div>
</div>
</section>
{"".join(examples)}
<section>
<div class="eyebrow">평가 요약</div>
<h2>정답셋 40문항 × 이미지 모드 3가지</h2>
<p class="meta">문항: 텍스트 25 · 그림 10 · 문서에 없음 5 (한국어 질문, 영어 교재). 채점: Claude Sonnet 5.5가 기대 답과 비교. 정답셋은 검수 전 초안이므로 1차 기준선입니다. 실행 {n_runs}건{f", 오류 {errors}건" if errors else ""}.</p>
<h3>답변 정확도와 속도</h3>
<table><tr><th>이미지 모드</th><th>텍스트 (25)</th><th>그림 (10)</th><th>문서에 없음 (5)</th><th>첫 글자</th><th>전체 (검증 포함)</th><th>질문당 비용</th></tr>{mode_rows}</table>
<p class="meta">비용은 답변(Opus 5.5)과 검증(Sonnet 5.5) 토큰으로 계산한 추정치입니다. 평가 전체 비용(채점 포함): 약 ${total_cost:.2f}.</p>
<h3>검색 성능 (정답 쪽이 상위 k개 안에 있는 비율)</h3>
<table><tr><th>문항</th><th>n</th><th>상위 1</th><th>상위 3</th><th>상위 6</th><th>MRR</th></tr>{ret_rows}</table>
<h3>검증 단계는 틀린 답을 잡았나</h3>
<table><tr><th></th><th>⚠ 확인 필요로 표시</th><th>✓ 통과</th></tr>
<tr><td>오답·부분 정답 ({bad})<br><small>답변 보류는 제외</small></td><td>{vt[("bad", "check")]}</td><td>{vt[("bad", "ok")]}</td></tr>
<tr><td>정답 ({good})</td><td>{vt[("good", "check")]}</td><td>{vt[("good", "ok")]}</td></tr></table>
<h3>결론</h3>
<ul>
<li><b>그림 질문에는 도구(tool) 모드가 가장 정확</b>했습니다. 그림 문항 정답률이 이미지 끄기 10% → 자동 30% → 도구 80%로 가장 높고, 질문당 비용은 자동보다 낮습니다(자동은 그림 3장을 항상 보내 입력 토큰이 가장 많음). 프로토타입의 기본값은 자동이며, 그림이 핵심인 질문은 왼쪽 설정에서 <b>도구</b>를 고르면 됩니다.</li>
<li>텍스트 문항은 세 모드 모두 84~88%로 비슷하고, 문서에 없는 질문 5개는 모든 모드에서 지어내지 않고 "문서에 없다"고 답했습니다.</li>
<li>검색은 정답 쪽을 상위 6개 안에 74% 찾지만 1위는 9%에 그칩니다. 한국어 질문이 같은 언어인 한국어 정리 노트를 먼저 끌어오기 때문으로, 질문 영어 변환·리랭커가 다음 개선 대상입니다.</li>
<li>답변 검증은 문제 답변 20건 중 7건을 표시하고 정답 91건 중 7건에 오경보를 냈습니다. 자동 판정이 아니라 사용자가 출처를 다시 확인하도록 돕는 보조 경고로 쓰는 것이 적합합니다.</li>
</ul>
<h3>출처와 라이선스</h3>
<p class="meta">교재: Dietmar Kennepohl, Steven Farmer, Krista Cunningham, Gamini Gunawardena (편집 Layne Morsch), 『Organic Chemistry I』 1장 “Structure and Bonding”, LibreTexts Chemistry. CC BY-SA 4.0 (1.2절은 CC BY-NC-SA 4.0). 이 문서는 비상업적 수업 제출용이며, 인용과 페이지 그림은 출처를 밝혀 사용했습니다. 예시에는 공개 라이선스 교재만 인용한 답변을 골랐습니다.</p>
</section>
</body></html>'''
    Path(out).write_text(doc, encoding="utf-8")
    print("examples", len(examples), "runs", n_runs, "cost", round(total_cost, 2))


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
