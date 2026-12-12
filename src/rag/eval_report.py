from math import ceil
from statistics import mean

from rag.evaluate import ANSWER_MODEL, JUDGE_MODEL, PRICES, TYPES, row_cost, write_json

SYMBOLS = {"correct": "✓", "partial": "△", "incorrect": "✗", "abstained": "∅", "error": "E"}
LABELS = {"text": "텍스트", "image": "그림", "unanswerable": "문서에 없음", "overall": "전체"}


def verdict(row):
    return "error" if "error" in row else row["grade"]["verdict"]


def mean_value(values):
    return mean(values) if values else None


def mode_summary(items, runs):
    accuracy = {}
    for kind in TYPES:
        scores = [verdict(row) for row in runs if row["type"] == kind]
        n = len(scores)
        accuracy[kind] = {
            "n": n, "expected": sum(item["type"] == kind for item in items),
            "correct": scores.count("correct") / n if n else None,
            "weighted": (scores.count("correct") + .5 * scores.count("partial")) / n if n else None,
        }
    ttft = sorted(row["ttft"] for row in runs if row.get("ttft") is not None)
    stages = ("answer", "verification")
    input_fields = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {
        "accuracy": accuracy, "n": len(runs), "errors": sum(verdict(row) == "error" for row in runs),
        "ttft_n": len(ttft), "ttft_mean": mean_value(ttft),
        "ttft_p90": ttft[ceil(.9 * len(ttft)) - 1] if ttft else None,
        "total_mean": mean_value([row["total_time"] for row in runs]),
        "verification_mean": mean_value([row["verification"]["elapsed"] for row in runs
                                         if "elapsed" in row["verification"]]),
        "input_mean": mean_value([sum(row["usage"][stage].get(key, 0) for stage in stages for key in input_fields)
                                  for row in runs]),
        "output_mean": mean_value([sum(row["usage"][stage].get("output_tokens", 0) for stage in stages)
                                   for row in runs]),
        "cost_mean": mean_value([row_cost(row, stages) for row in runs]),
    }


def verification_summary(runs, modes):
    groups = {mode: [row for row in runs if row["mode"] == mode] for mode in modes}
    groups["overall"] = runs
    tables = {}
    disagreements = []
    for mode, rows in groups.items():
        table = dict.fromkeys(("tp", "fn", "fp", "tn", "excluded"), 0)
        for row in rows:
            grade = verdict(row)
            verified = row["verification"]
            actual = verified.get("overall")
            problem = row["type"] != "unanswerable" and grade in {"incorrect", "partial"}
            if (grade != "correct" and not problem) or actual not in {"ok", "check"}:
                table["excluded"] += 1
                continue
            flagged = actual == "check"
            key = ("tp" if flagged else "fn") if problem else ("fp" if flagged else "tn")
            table[key] += 1
            if mode == "overall" and key in {"fn", "fp"}:
                disagreements.append({
                    "id": row["id"], "mode": row["mode"], "grade": grade, "verifier": actual,
                    "flags": [claim for claim in verified["claims"] if claim["verdict"] != "supported"],
                })
        positives, negatives = table["tp"] + table["fn"], table["tn"] + table["fp"]
        table["problem_recall"] = table["tp"] / positives if positives else None
        table["specificity"] = table["tn"] / negatives if negatives else None
        tables[mode] = table
    return {"tables": tables, "disagreements": disagreements}


def pct(value):
    return "—" if value is None else f"{value:.1%}"


def number(value, digits=2):
    return "—" if value is None else f"{value:,.{digits}f}"


def money(value):
    return "—" if value is None else f"${value:.4f}"


def page_labels(pages):
    return ", ".join(f'{row["file"]} p{row["page"]}' for row in pages) or "—"


def conclusions(metrics, retrieval, verification, complete):
    bullets = []
    counts = {mode: summary["n"] for mode, summary in metrics.items()}
    if complete and all(counts.values()) and len(counts) == 3:
        def score(mode):
            return mean(metrics[mode]["accuracy"][kind]["weighted"] for kind in TYPES)

        best = max(counts, key=lambda mode: (score(mode), -metrics[mode]["total_mean"]))
        bullets.append(f"세 유형의 가중 정답률을 같은 비중으로 평균하면 {best} 모드가 {pct(score(best))}로 "
                       f"가장 높아 기본값으로 적합하다. 평균 응답 시간은 {number(metrics[best]['total_mean'])}초였다.")
        figures = ", ".join(
            f"{mode} {pct(metrics[mode]['accuracy']['image']['correct'])} "
            f"({money(metrics[mode]['cost_mean'])}/문항)" for mode in counts
        )
        bullets.append(f"그림 문항의 엄격 정답률과 전체 문항당 평균 비용은 {figures}였다.")
    elif any(counts.values()):
        paired = ", ".join(f"{mode} {count}건" for mode, count in counts.items())
        bullets.append(f"모드별 실행 수는 {paired}으로, 세 모드의 비교에 필요한 결과가 아직 없다.")
    misses = retrieval["misses"]
    if misses:
        bullets.append(f"상위 6개 청크에서 LibreTexts 정답 쪽을 찾지 못한 문항은 {len(misses)}개였다 "
                       f"(텍스트 {sum(row['type'] == 'text' for row in misses)}개, "
                       f"그림 {sum(row['type'] == 'image' for row in misses)}개).")
    else:
        bullets.append("검색을 평가한 답변 가능 문항에서 상위 6개 내 누락은 0건이었다.")
    table = verification["tables"]["overall"]
    timings = [(summary["verification_mean"], mode) for mode, summary in metrics.items()
               if summary["verification_mean"] is not None]
    if timings:
        seconds = ", ".join(f"{mode} {number(value)}초" for value, mode in timings)
        assessment = " 이 결과에서 검증은 보조 경고로 쓰는 편이 적합하다." if table["fn"] > table["tp"] else ""
        bullets.append(f"검증은 문제 답변 {table['tp'] + table['fn']}건 중 {table['tp']}건을 표시했고, "
                       f"정답 {table['tn'] + table['fp']}건 중 {table['fp']}건에도 표시했다. "
                       f"평균 검증 시간은 {seconds}였다.{assessment}")
    elif not counts or not any(counts.values()):
        bullets.append("완료된 답변이 0건이므로 검증의 정확도와 지연은 산출할 수 없다.")
    return bullets


def export_report(directory, setup, items, retrieval, runs, cost, state):
    work = setup["work"]
    modes = work["modes"]
    metrics = {mode: mode_summary(items, [row for row in runs if row["mode"] == mode]) for mode in modes}
    verification = verification_summary(runs, modes)
    lookup = {(row["id"], row["mode"]): row for row in runs}
    matrix = {
        item["id"]: {mode: verdict(lookup[item["id"], mode]) if (item["id"], mode) in lookup else None
                     for mode in modes}
        for item in items
    }
    viewed = {row["id"]: row["pages"] for row in runs if row["mode"] == "tool"}
    complete = (state == "완료" and all(summary["n"] == len(items) for summary in metrics.values())
                and all(all(group["n"] for group in summary["accuracy"].values()) for summary in metrics.values()))
    notes = conclusions(metrics, retrieval, verification, complete)
    models = {"answer": ANSWER_MODEL, "verifier": JUDGE_MODEL, "judge": JUDGE_MODEL}
    write_json(directory / "summary.json", {
        "state": state, "setup": setup, "models": models, "prices_per_mtok": PRICES, "retrieval": retrieval,
        "modes": metrics, "matrix": matrix, "tool_pages": viewed, "verification": verification,
        "total_api_cost": cost, "conclusions": notes,
    })

    lines = [
        "# RAG 평가", "", f"상태 — {state}", "", "## 설정", "",
        f"- 날짜 (UTC) — {setup['date']}",
        f"- 기준 커밋 — `{setup['commit']}`",
        f"- 모델 — 답변 `{ANSWER_MODEL}`, 검증·채점 `{JUDGE_MODEL}`",
        "- " + ", ".join(f"`{key}={value}`" for key, value in work["config"].items()),
        f"- 인덱스 — 문서 {setup['index_stats']['documents']}개 · 청크 {setup['index_stats']['chunks']}개 "
        f"· 페이지 {setup['index_stats']['page_images']}개",
        f"- 전체 API 사용량 추정 비용 (채점·채점기 검사 포함) — {money(cost)}",
        "", "## 검색", "",
        "| 유형 | 문항 수 | Recall@1 | Recall@3 | Recall@6 | MRR |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for kind, data in retrieval["metrics"].items():
        lines.append(f"| {LABELS[kind]} | {data['n']} | {pct(data['recall@1'])} | {pct(data['recall@3'])} "
                     f"| {pct(data['recall@6'])} | {number(data['mrr'], 3)} |")
    lines += ["", "### 상위 6개 검색 실패", ""]
    for miss in retrieval["misses"]:
        expected = page_labels(miss["expected"])
        top = ", ".join(f'{hit["file"]} p{hit["pages"][0]}–{hit["pages"][1]}' for hit in miss["top"]) or "—"
        lines.append(f"- {miss['id']} · 기대 {expected} · 검색 {top}")
    if not retrieval["misses"]:
        lines.append("없음")

    lines += [
        "", "## 모드 비교", "",
        "유형별 정답률은 엄격 / 가중(부분 정답 0.5점) 순이다. 오류는 0점으로 계산한다. "
        "총시간은 사전 계산한 질문 임베딩으로 검색을 시작해 검증 결과를 받을 때까지다. "
        "문항당 토큰·비용은 답변과 검증을 포함한다. 캐시 쓰기 단가는 기본 입력 단가의 1.25배로 계산했다. "
        "입력 토큰에는 캐시 읽기와 쓰기가 포함된다. 첫 토큰이 기록된 실행의 p90은 최근접 순위로 계산한다.",
        "", "| 모드 | 완료/오류 | 텍스트 | 그림 | 문서에 없음 | 첫 토큰 평균 (초) | 첫 토큰 p90 (초) | "
        "총시간 평균 (초) | 평균 입력 토큰 | 평균 출력 토큰 | 문항당 비용 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, data in metrics.items():
        cells = [mode, f"{data['n']}/{data['errors']}"]
        cells.extend(f"{pct(data['accuracy'][kind]['correct'])} / {pct(data['accuracy'][kind]['weighted'])}"
                     for kind in TYPES)
        cells.extend(number(data[key], digits) for key, digits in (
            ("ttft_mean", 2), ("ttft_p90", 2), ("total_mean", 2), ("input_mean", 0), ("output_mean", 0),
        ))
        cells.append(money(data["cost_mean"]))
        lines.append("| " + " | ".join(cells) + " |")

    lines += ["", "## 문항별 결과", "",
              "✓ 정답 · △ 부분 정답 · ✗ 오답 · ∅ 문서 근거 없음 · E 오류 · — 미실행",
              "", "| 문항 | " + " | ".join(modes) + " | tool에서 열어 본 쪽 |",
              "|---|" + "---:|" * len(modes) + "---|"]
    for item_id, by_mode in matrix.items():
        cells = [item_id, *(SYMBOLS.get(by_mode[mode], "—") for mode in modes), page_labels(viewed.get(item_id, []))]
        lines.append("| " + " | ".join(cells) + " |")

    lines += [
        "", "## 검증 정확도", "",
        "문제 답변 모집단은 답변 가능 문항에서 오답·부분 정답으로 채점된 실행이다. "
        "정답 모집단은 모든 유형에서 정답으로 채점된 실행이다. 검증 결과가 없거나 두 모집단에 속하지 않으면 제외한다.",
        "", "| 모드 | 문제 / check | 문제 / ok | 정답 / check | 정답 / ok | 제외 | 문제 재현율 | 정답 통과율 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, data in verification["tables"].items():
        cells = [LABELS.get(mode, mode), *(str(data[key]) for key in ("tp", "fn", "fp", "tn", "excluded")),
                 pct(data["problem_recall"]), pct(data["specificity"])]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "### 채점과 검증의 불일치", ""]
    for row in verification["disagreements"]:
        flags = " / ".join(f'{flag["verdict"]} · {flag["text"]} · {flag["reason"]}' for flag in row["flags"]) or "없음"
        lines.append(f"- {row['id']} / {row['mode']} · 채점 {row['grade']} · 검증 {row['verifier']} · 플래그 {flags}")
    if not verification["disagreements"]:
        lines.append("없음")
    lines += ["", "## 결론", "", *(f"- {note}" for note in notes)]
    (directory / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
