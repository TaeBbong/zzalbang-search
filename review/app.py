"""짤 검수 UI 서버.

실행:  uv run uvicorn review.app:app --port 8765
접속:  http://localhost:8765
"""

from __future__ import annotations

import json
import mimetypes
import sys
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from common import CATEGORIES, ITEMS, connect, now, resolve_media  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
mimetypes.add_type("image/webp", ".webp")  # Windows 기본 MIME 표에 없는 경우가 있음

app = FastAPI(title="zzalbang review")
conn = connect()

# 큐 모드별 조건. 검수 안 된 것만 대상으로 하되 history는 최근 검수 기록을 다시 본다.
QUEUE_FILTERS = {
    "unsure": "r.key IS NULL AND t.verdict = 'unsure'",
    "keep": "r.key IS NULL AND t.verdict = 'keep'",
    "drop": "r.key IS NULL AND t.verdict = 'drop'",
    "unclassified": "r.key IS NULL AND (t.key IS NULL OR t.status != 'done')",
    "all": "r.key IS NULL",
    "history": "r.key IS NOT NULL",
}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/media/{path:path}")
def media(path: str) -> FileResponse:
    target = resolve_media(path)
    if target is None:
        raise HTTPException(404)
    return FileResponse(target, headers={"Cache-Control": "max-age=86400"})


@app.get("/api/meta")
def meta() -> dict:
    return {"categories": CATEGORIES, "modes": list(QUEUE_FILTERS)}


@app.get("/api/queue")
def queue(mode: str = "unsure", limit: int = 24, category: str | None = None) -> list[dict]:
    if mode not in QUEUE_FILTERS:
        raise HTTPException(400, f"unknown mode: {mode}")
    where = QUEUE_FILTERS[mode]
    params: list = []
    if category:
        where += " AND COALESCE(r.category, t.category) = ?"
        params.append(category)
    order = "r.reviewed_at DESC" if mode == "history" else "i.seen_at DESC"
    rows = conn.execute(
        f"""SELECT i.key, i.source, i.source_id, i.page_url, i.media_type, i.image_path, i.video_url,
                   t.title, t.tags, t.verdict, t.category AS ai_category, t.person_type, t.text_in_image, t.summary,
                   t.reason, t.confidence, t.profanity,
                   r.decision, r.category AS review_category
            FROM ({ITEMS}) i
            LEFT JOIN triage t ON t.key = i.key
            LEFT JOIN review r ON r.key = i.key
            WHERE {where}
            ORDER BY {order}
            LIMIT ?""",
        (*params, min(max(limit, 1), 200)),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["title"] = d["title"] or ""  # 아직 재생성 전이면 비어 있음
        d["tags"] = json.loads(d["tags"] or "[]")
        d["image_url"] = f"/media/{d.pop('image_path')}"
        out.append(d)
    return out


class Decision(BaseModel):
    key: str
    decision: Literal["keep", "drop"]
    category: str | None = None


class ReviewBody(BaseModel):
    items: list[Decision]


@app.post("/api/review")
def review(body: ReviewBody) -> dict:
    ts = now()
    for d in body.items:
        if d.category is not None and d.category not in CATEGORIES:
            raise HTTPException(400, f"unknown category: {d.category}")
    conn.executemany(
        """INSERT INTO review (key, decision, category, reviewed_at) VALUES (?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET decision=excluded.decision, category=excluded.category,
               reviewed_at=excluded.reviewed_at""",
        [(d.key, d.decision, d.category, ts) for d in body.items],
    )
    conn.commit()
    return {"saved": len(body.items)}


class UndoBody(BaseModel):
    keys: list[str]


@app.post("/api/undo")
def undo(body: UndoBody) -> dict:
    conn.executemany("DELETE FROM review WHERE key = ?", [(k,) for k in body.keys])
    conn.commit()
    return {"undone": len(body.keys)}


# ---------------------------------------------------------------- 검색 평가 라벨링

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"
EVAL_QUERIES = EVAL_DIR / "queries.jsonl"
EVAL_SEEDS = EVAL_DIR / "seed_queries.txt"


def _read_eval() -> dict[str, dict]:
    if not EVAL_QUERIES.exists():
        return {}
    rows = [json.loads(line) for line in EVAL_QUERIES.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {r["query"]: r for r in rows}


@app.get("/label")
def label_page() -> FileResponse:
    return FileResponse(STATIC / "label.html")


@app.get("/api/eval/queries")
def eval_queries() -> dict:
    labeled = _read_eval()
    seeds = []
    if EVAL_SEEDS.exists():
        seeds = [s.strip() for s in EVAL_SEEDS.read_text(encoding="utf-8").splitlines()
                 if s.strip() and not s.startswith("#")]
    extra = [q for q in labeled if q not in seeds]
    return {
        "queries": [
            {"query": q, "relevant": labeled.get(q, {}).get("relevant", [])} for q in seeds + extra
        ]
    }


class EvalLabel(BaseModel):
    query: str
    relevant: list[int]


@app.post("/api/eval/queries")
def save_eval(body: EvalLabel) -> dict:
    q = body.query.strip()
    if not q:
        raise HTTPException(400, "검색어가 비었습니다")
    labeled = _read_eval()
    labeled[q] = {"query": q, "relevant": sorted(set(body.relevant)), "updated_at": now()}
    EVAL_DIR.mkdir(exist_ok=True)
    EVAL_QUERIES.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in labeled.values()), encoding="utf-8"
    )
    return {"saved": len(labeled[q]["relevant"]), "total_queries": len(labeled)}


@app.get("/api/stats")
def stats() -> dict:
    total = conn.execute(f"SELECT COUNT(*) FROM ({ITEMS})").fetchone()[0]
    reviewed = dict(conn.execute("SELECT decision, COUNT(*) FROM review GROUP BY decision").fetchall())
    pending = dict(
        conn.execute(
            f"""SELECT COALESCE(t.verdict, 'unclassified'), COUNT(*)
                FROM ({ITEMS}) i
                LEFT JOIN triage t ON t.key = i.key AND t.status = 'done'
                LEFT JOIN review r ON r.key = i.key
                WHERE r.key IS NULL
                GROUP BY 1"""
        ).fetchall()
    )
    return {"total": total, "reviewed": reviewed, "pending": pending}
