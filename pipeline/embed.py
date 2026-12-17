"""짤 임베딩 생성·저장.

짤마다 두 종류의 텍스트를 임베딩한다.
  visual : 무엇이 보이는지 (AI 제목, AI 요약, 짤 속 글자, AI 태그)
  usage  : 언제 쓰는지   (쓰기 좋은 상황, 감정, 예상 검색어, 밈 이름)
검색어는 보통 "상황"을 말하므로 usage가 주 신호이고, visual은 "고양이 놀람" 같은 묘사형 검색을 받는다.

벡터는 정규화한 float16으로 pipeline DB의 embedding 테이블에 모델별로 저장한다.
텍스트가 바뀐 짤만 다시 임베딩하므로 반복 실행해도 된다(분류가 진행되는 동안 --follow로 따라갈 수 있음).

명령:
  build  [--model bge-m3|qwen3-0.6b] [--follow]  : 임베딩 생성
  stats                                          : 모델별 현황
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ITEMS, connect, now  # noqa: E402


@dataclass(frozen=True)
class EmbedModel:
    key: str
    hf_id: str
    query_prompt: str | None  # 검색어 쪽에만 붙이는 지시문(모델 권장 형식)


MODELS = {
    "bge-m3": EmbedModel("bge-m3", "BAAI/bge-m3", None),
    "qwen3-0.6b": EmbedModel(
        "qwen3-0.6b",
        "Qwen/Qwen3-Embedding-0.6B",
        "Instruct: 주어진 상황이나 감정 설명에 어울리는 짤(밈 이미지)을 찾아라\nQuery: ",
    ),
}
DEFAULT_MODEL = os.environ.get("ZZAL_EMBED_MODEL", "bge-m3")
KINDS = ("visual", "usage")

SCHEMA = """
CREATE TABLE IF NOT EXISTS embedding (
    key        TEXT NOT NULL,
    model      TEXT NOT NULL,
    kind       TEXT NOT NULL,              -- visual | usage
    text_hash  TEXT NOT NULL,              -- 임베딩한 텍스트의 해시(바뀌면 다시 계산)
    vector     BLOB NOT NULL,              -- 정규화 float16
    updated_at TEXT NOT NULL,
    PRIMARY KEY (key, model, kind)
);
CREATE INDEX IF NOT EXISTS idx_embedding_model ON embedding(model, kind);
"""

# 검색 노출 대상과 같은 조건: AI keep/unsure 중 사람이 제외하지 않은 것 + 사람이 남긴 것.
# 텍스트는 모두 triage가 이미지만 보고 만든 것(stage='vision')만 쓴다.
TARGET_SQL = f"""
SELECT i.key, t.title, t.tags,
       t.summary, t.text_in_image, t.situations, t.emotions, t.queries, t.meme_name
FROM ({ITEMS}) i
JOIN triage t ON t.key = i.key AND t.status = 'done' AND t.stage = 'vision'
LEFT JOIN review r ON r.key = i.key
WHERE r.decision = 'keep' OR (r.decision IS NULL AND t.verdict IN ('keep', 'unsure'))
"""


def _list(value: str | None) -> list[str]:
    try:
        return [s for s in json.loads(value or "[]") if isinstance(s, str)]
    except json.JSONDecodeError:
        return []


def doc_texts(row) -> dict[str, str]:
    """짤 한 건의 임베딩용 텍스트(kind별). 빈 kind는 빠진다."""
    tags = _list(row["tags"])
    visual = "\n".join(filter(None, [
        row["title"],
        row["summary"],
        f"짤 속 글자: {row['text_in_image']}" if row["text_in_image"] else None,
        f"태그: {', '.join(tags)}" if tags else None,
    ]))
    situations, emotions, queries = _list(row["situations"]), _list(row["emotions"]), _list(row["queries"])
    usage = "\n".join(filter(None, [
        f"밈: {row['meme_name']}" if row["meme_name"] else None,
        f"이럴 때: {' / '.join(situations)}" if situations else None,
        f"감정: {', '.join(emotions)}" if emotions else None,
        f"검색어: {', '.join(queries)}" if queries else None,
    ]))
    return {k: v for k, v in (("visual", visual), ("usage", usage)) if v.strip()}


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def pack(vec: np.ndarray) -> bytes:
    return vec.astype(np.float16).tobytes()


def unpack(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float16)


def load_model(key: str, device: str | None = None):
    """sentence-transformers 모델을 연다. GPU가 있으면 float16으로."""
    import torch
    from sentence_transformers import SentenceTransformer

    spec = MODELS[key]
    device = device or os.environ.get("ZZAL_EMBED_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
    kwargs = {"model_kwargs": {"torch_dtype": torch.float16}} if device.startswith("cuda") else {}
    return SentenceTransformer(spec.hf_id, device=device, **kwargs)


def encode_docs(model, texts: list[str], batch_size: int = 32) -> np.ndarray:
    return model.encode(texts, batch_size=batch_size, normalize_embeddings=True, convert_to_numpy=True)


def encode_query(model, key: str, query: str) -> np.ndarray:
    prompt = MODELS[key].query_prompt
    return model.encode([query], normalize_embeddings=True, convert_to_numpy=True, prompt=prompt)[0]


def ensure_schema(conn) -> None:
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------- 명령


def pending_work(conn, model_key: str) -> list[tuple[str, str, str, str]]:
    """(key, kind, text, hash) 중 아직 없거나 텍스트가 바뀐 것."""
    have = {
        (r["key"], r["kind"]): r["text_hash"]
        for r in conn.execute("SELECT key, kind, text_hash FROM embedding WHERE model = ?", (model_key,))
    }
    work = []
    for row in conn.execute(TARGET_SQL):
        for kind, text in doc_texts(row).items():
            h = text_hash(text)
            if have.get((row["key"], kind)) != h:
                work.append((row["key"], kind, text, h))
    return work


def build_once(conn, model_key: str, args, cache: dict) -> None:
    work = pending_work(conn, model_key)
    if not work:
        return
    model = cache.get(model_key)
    if model is None:
        t = time.monotonic()
        model = load_model(model_key)
        print(f"모델 {MODELS[model_key].hf_id} 로드 {time.monotonic() - t:.1f}s ({model.device})", flush=True)
    print(f"[{model_key}] 임베딩 {len(work)}건 시작", flush=True)
    t = time.monotonic()
    for start in range(0, len(work), args.chunk):
        chunk = work[start : start + args.chunk]
        vecs = encode_docs(model, [w[2] for w in chunk], args.batch)
        conn.executemany(
            """INSERT INTO embedding (key, model, kind, text_hash, vector, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(key, model, kind) DO UPDATE SET text_hash=excluded.text_hash,
                   vector=excluded.vector, updated_at=excluded.updated_at""",
            [(k, model_key, kind, h, pack(v), now()) for (k, kind, _, h), v in zip(chunk, vecs)],
        )
        conn.commit()
        done = start + len(chunk)
        print(f"  {done}/{len(work)} ({done / (time.monotonic() - t):.1f}건/s)", flush=True)
    if len(args.models) == 1:
        cache[model_key] = model  # 모델이 하나면 계속 올려둔다
    else:
        # 여러 모델을 번갈아 돌릴 때는 GPU 메모리(6GB)를 위해 매번 내린다
        del model
        import torch

        torch.cuda.empty_cache()


def cmd_build(args) -> None:
    args.models = list(MODELS) if args.model == "all" else [args.model]
    conn = connect()
    ensure_schema(conn)
    cache: dict = {}
    while True:
        for key in args.models:
            build_once(conn, key, args, cache)
        if not args.follow:
            break
        time.sleep(args.poll)


def cmd_stats(args) -> None:
    conn = connect()
    ensure_schema(conn)
    targets = conn.execute(f"SELECT COUNT(*) FROM ({TARGET_SQL})").fetchone()[0]
    print(f"임베딩 대상 짤: {targets}")
    for r in conn.execute("SELECT model, kind, COUNT(*) n FROM embedding GROUP BY 1, 2 ORDER BY 1, 2"):
        print(f"  {r['model']:<12} {r['kind']:<7} {r['n']}")
    for key in MODELS:
        print(f"  {key}: 남은 작업 {len(pending_work(conn, key))}건")


def main() -> None:
    p = argparse.ArgumentParser(description="짤 임베딩")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("build", help="임베딩 생성(변경분만)")
    sp.add_argument("--model", choices=[*MODELS, "all"], default=DEFAULT_MODEL, help="all이면 모든 모델을 번갈아")
    sp.add_argument("--batch", type=int, default=32)
    sp.add_argument("--chunk", type=int, default=512, help="한 번에 저장하는 단위")
    sp.add_argument("--follow", action="store_true", help="새 분류 결과를 계속 따라가며 임베딩")
    sp.add_argument("--poll", type=float, default=300)
    sp.set_defaults(func=cmd_build)
    sp = sub.add_parser("stats", help="현황")
    sp.set_defaults(func=cmd_stats)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
