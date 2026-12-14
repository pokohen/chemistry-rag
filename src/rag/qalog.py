"""Question log: one row per question asked in the web app, with its cost and evaluation.

Kept in its own SQLite file (data/logs.db) so that replacing the search index
(data/rag.db) on a deploy never touches the history.
"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DAY_ZONE = ZoneInfo("Asia/Seoul")  # days, and the daily budget, follow Korean time
STATUSES = ("done", "error", "refusal", "cancelled", "duplicate", "budget")
SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_log (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,          -- UTC, ISO 8601
  day TEXT NOT NULL,                 -- Korean date, YYYY-MM-DD
  question TEXT NOT NULL,
  answer TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  message TEXT,                      -- error/refusal text shown to the user
  settings TEXT NOT NULL,            -- JSON
  attempts INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0,
  partial INTEGER NOT NULL DEFAULT 0,  -- 1: a call's tokens are unknown (stopped or failed mid-call)
  elapsed REAL,                      -- seconds from the question to the end
  ttft REAL,                         -- seconds from the question to the first answer text
  stages TEXT NOT NULL DEFAULT '{}', -- JSON: tokens per stage
  retrieval TEXT NOT NULL DEFAULT '{}',  -- JSON: mode, fallbacks, top sources
  evaluations TEXT NOT NULL DEFAULT '[]' -- JSON: one evaluation per attempt
);
CREATE INDEX IF NOT EXISTS qa_log_day ON qa_log(day);
"""
JSON_FIELDS = ("settings", "stages", "retrieval", "evaluations")


def open_log(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


def today(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(DAY_ZONE).date().isoformat()


def record(path: Path, entry: dict, now: datetime | None = None) -> int:
    """Store one question. ``now`` is when it was asked: its Korean day carries the cost."""
    now = now or datetime.now(timezone.utc)
    if entry["status"] not in STATUSES:
        raise ValueError(f"unknown status {entry['status']}")
    row = {
        "created_at": now.isoformat(timespec="seconds"), "day": today(now),
        "question": entry["question"], "answer": entry.get("answer", ""), "status": entry["status"],
        "message": entry.get("message"), "attempts": entry.get("attempts", 0),
        "cost_usd": round(entry.get("cost_usd", 0.0), 6), "partial": int(bool(entry.get("partial"))),
        "elapsed": entry.get("elapsed"),
        "ttft": entry.get("ttft"),
        **{field: json.dumps(entry.get(field, {} if field != "evaluations" else []), ensure_ascii=False)
           for field in JSON_FIELDS},
    }
    with closing(open_log(path)) as conn, conn:
        cursor = conn.execute(
            f"INSERT INTO qa_log ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        return cursor.lastrowid


def day_cost(path: Path, day: str | None = None) -> float:
    if not path.exists():
        return 0.0
    with closing(open_log(path)) as conn:
        return conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM qa_log WHERE day = ?",
                            (day or today(),)).fetchone()[0]


def _decode(row: sqlite3.Row) -> dict:
    item = dict(row)
    for field in JSON_FIELDS:
        if field in item:
            item[field] = json.loads(item[field])
    return item


def final_evaluation(evaluations: list[dict], attempts: int) -> dict | None:
    """The evaluation of the answer that was kept (the last attempt), if it succeeded.

    An earlier attempt's scores describe an answer the user no longer sees.
    """
    last = evaluations[-1] if evaluations else None
    if last and last.get("status") == "done" and last.get("attempt") == attempts:
        return last
    return None


def list_entries(path: Path, limit: int = 50, before: int | None = None) -> list[dict]:
    if not path.exists():
        return []
    with closing(open_log(path)) as conn:
        rows = conn.execute(
            """SELECT id, created_at, day, question, status, message, attempts, cost_usd, partial, elapsed,
                      ttft, settings, evaluations FROM qa_log WHERE id < ? ORDER BY id DESC LIMIT ?""",
            (before or 2**63 - 1, limit)).fetchall()
    result = []
    for row in rows:
        item = _decode(row)
        item["evaluation"] = final_evaluation(item.pop("evaluations"), item["attempts"])
        result.append(item)
    return result


def get_entry(path: Path, entry_id: int) -> dict | None:
    if not path.exists():
        return None
    with closing(open_log(path)) as conn:
        row = conn.execute("SELECT * FROM qa_log WHERE id = ?", (entry_id,)).fetchone()
    return _decode(row) if row else None


def summary(path: Path, days: int = 14, now: datetime | None = None) -> list[dict]:
    """Per Korean day, newest first: counts, cost, latency, retries and average scores."""
    now = now or datetime.now(timezone.utc)
    first = (now.astimezone(DAY_ZONE).date() - timedelta(days=days - 1)).isoformat()
    if not path.exists():
        return []
    with closing(open_log(path)) as conn:
        rows = conn.execute(
            "SELECT day, status, attempts, cost_usd, elapsed, ttft, evaluations FROM qa_log "
            "WHERE day >= ? ORDER BY day DESC", (first,)).fetchall()
    days_out: dict[str, dict] = {}
    for row in rows:
        day = days_out.setdefault(row["day"], {
            "day": row["day"], "questions": 0, "answered": 0, "failed": 0, "reused": 0, "cost_usd": 0.0,
            "retried": 0, "evaluated": 0, "flagged": 0, "_elapsed": [], "_ttft": [], "_scores": [],
        })
        day["questions"] += 1
        day["cost_usd"] += row["cost_usd"]
        status = row["status"]
        if status == "duplicate":
            day["reused"] += 1
            continue
        if status != "done":
            day["failed"] += status in {"error", "refusal", "budget"}
            continue
        day["answered"] += 1
        day["retried"] += row["attempts"] > 1
        if row["elapsed"] is not None:
            day["_elapsed"].append(row["elapsed"])
        if row["ttft"] is not None:
            day["_ttft"].append(row["ttft"])
        final = final_evaluation(json.loads(row["evaluations"]), row["attempts"])
        if final:
            day["evaluated"] += 1
            day["flagged"] += final["overall"] == "check"
            day["_scores"].append({**final["scores"], "groundedness": final["groundedness"]})
    result = []
    for day in days_out.values():
        elapsed, ttft, scores = day.pop("_elapsed"), day.pop("_ttft"), day.pop("_scores")
        day["cost_usd"] = round(day["cost_usd"], 4)
        day["avg_elapsed"] = sum(elapsed) / len(elapsed) if elapsed else None
        day["avg_ttft"] = sum(ttft) / len(ttft) if ttft else None
        day["avg_scores"] = {key: sum(item[key] for item in scores) / len(scores)
                             for key in ("relevance", "completeness", "clarity", "groundedness")} if scores else None
        result.append(day)
    return result
