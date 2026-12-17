"""짤 검색 API.

실행:  uv run uvicorn api.main:app --port 8000 --reload
문서:  http://localhost:8000/docs

검색 방식(mode)
  keyword : 제목·태그·AI 설명의 단어 매칭
  vector  : 임베딩 유사도(검색어 ↔ 짤의 "쓰임새"/"보이는 것" 설명)
  hybrid  : 두 순위를 RRF로 합침(기본). 밈 이름 같은 고유명사는 keyword가, 상황 설명은 vector가 잡는다
임베딩이 아직 없으면 keyword로 동작한다. 응답 형태(Item, SearchResponse)는 방식과 무관하게 같다.

환경변수: ZZAL_EMBED_MODEL(기본 bge-m3), ZZAL_SEARCH_MODE(기본 hybrid), ZZAL_EMBED_DEVICE(cuda/cpu)
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import numpy as np
from PIL import Image
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from common import ITEMS, assign_ids, connect, media_path, resolve_media  # noqa: E402
from embed import DEFAULT_MODEL, MODELS  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vector import VectorIndex  # noqa: E402

mimetypes.add_type("image/webp", ".webp")
RELOAD_SECONDS = 300
DEFAULT_MODE = os.environ.get("ZZAL_SEARCH_MODE", "hybrid")
VECTOR_TOP = 300      # 벡터 검색에서 결과로 넘길 최대 개수
RRF_K = 60            # RRF 상수(순위 차이를 얼마나 완만하게 볼지)
KEYWORD_WEIGHT = 1.0  # RRF에서 키워드 순위 가중치
VECTOR_WEIGHT = 1.0   # RRF에서 벡터 순위 가중치

SearchMode = Literal["keyword", "vector", "hybrid"]

# 검색 노출 대상: AI가 keep/unsure로 본 것 중 사람이 제외하지 않은 것 + 사람이 남긴 것.
# 제목·태그·설명은 triage가 이미지만 보고 만든 것(stage='vision')만 쓴다. 원본 사이트의 제목·태그는 쓰지 않는다.
VISIBLE_SQL = f"""
SELECT i.key, i.page_url, i.media_type, i.image_path, i.video_url, i.video_path, i.upload_date, i.seen_at,
       t.title, t.tags, t.summary, t.text_in_image, t.profanity, t.person_type, t.verdict,
       t.situations, t.emotions, t.queries, t.meme_name,
       r.decision
FROM ({ITEMS}) i
JOIN triage t ON t.key = i.key AND t.status = 'done' AND t.stage = 'vision'
LEFT JOIN review r ON r.key = i.key
WHERE r.decision = 'keep'
   OR (r.decision IS NULL AND t.verdict IN ('keep', 'unsure'))
"""


class Item(BaseModel):
    id: int
    title: str
    tags: list[str]
    summary: str | None
    textInImage: str | None
    mediaType: Literal["image", "video"]
    imageUrl: str
    videoUrl: str | None
    sourceUrl: str
    uploadDate: str | None
    profanity: bool
    width: int | None
    height: int | None
    situations: list[str]
    emotions: list[str]
    memeName: str | None


class SearchResponse(BaseModel):
    query: str
    total: int
    offset: int
    items: list[Item]
    mode: str = "keyword"         # 실제로 쓴 방식(임베딩이 없으면 keyword로 내려감)
    model: str | None = None      # 벡터를 쓴 경우 임베딩 모델


class ItemDetail(BaseModel):
    item: Item
    related: list[Item]


@dataclass
class Entry:
    key: str
    item: Item
    seen_at: str = ""  # 수집 시각(최신순 정렬)
    # 검색용 정규화 텍스트(필드별 가중치)
    fields: list[tuple[str, float]] = field(default_factory=list)
    tag_set: set[str] = field(default_factory=set)


def norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


class Store:
    """검색 대상 짤을 메모리에 올려두고 주기적으로 다시 읽는다."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []
        self.by_id: dict[int, Entry] = {}
        self.loaded_at = 0.0
        self.lock = threading.Lock()
        self._dims: dict[str, tuple[int, int]] = {}
        self.indexes: dict[str, VectorIndex] = {}  # 모델별, 처음 쓸 때 만든다

    def dims(self, image_path: str) -> tuple[int | None, int | None]:
        if image_path not in self._dims:
            try:
                with Image.open(media_path(image_path)) as im:
                    self._dims[image_path] = im.size
            except Exception:  # noqa: BLE001 - 깨진 파일은 크기 없이 노출
                return None, None
        return self._dims[image_path]

    def reload(self) -> None:
        conn = connect()
        rows = conn.execute(VISIBLE_SQL).fetchall()
        ids = assign_ids(conn, [r["key"] for r in rows])
        conn.close()
        entries = []
        for r in rows:
            all_tags = json.loads(r["tags"] or "[]")
            w, h = self.dims(r["image_path"])
            situations = json.loads(r["situations"] or "[]")
            emotions = json.loads(r["emotions"] or "[]")
            queries = json.loads(r["queries"] or "[]")
            item = Item(
                id=ids[r["key"]],
                title=r["title"] or r["summary"] or "",
                tags=all_tags,
                summary=r["summary"],
                textInImage=r["text_in_image"] or None,
                mediaType=r["media_type"] or "image",
                imageUrl=f"/media/{r['image_path']}",
                # 원본 사이트는 외부 사이트에서 영상을 불러오는 것(핫링크)을 막으므로,
                # 우리 서버에 받아둔 영상만 준다. 없으면 null(포스터 이미지로 대체)
                videoUrl=f"/media/{r['video_path']}" if r["video_path"] else None,
                sourceUrl=r["page_url"],
                uploadDate=r["upload_date"],
                profanity=bool(r["profanity"]),
                width=w,
                height=h,
                situations=situations,
                emotions=emotions,
                memeName=r["meme_name"],
            )
            entries.append(Entry(
                key=r["key"],
                item=item,
                seen_at=r["seen_at"] or "",
                fields=[
                    (norm(item.title), 3.0),
                    (norm(r["meme_name"]), 3.0),
                    (norm(" ".join(all_tags)), 2.0),
                    (norm(" ".join(situations + queries)), 2.0),
                    (norm(" ".join(emotions)), 1.5),
                    (norm(item.textInImage), 1.5),
                    (norm(item.summary), 1.0),
                ],
                tag_set={norm(t) for t in all_tags},
            ))
        entries.sort(key=lambda e: (e.seen_at, e.item.id), reverse=True)  # 최신 수집순 기본
        keys = [e.key for e in entries]
        conn = connect()
        for index in self.indexes.values():
            index.rebuild(conn, keys)
        conn.close()
        with self.lock:
            self.entries = entries
            self.by_id = {e.item.id: e for e in entries}
            self.pos = {e.item.id: i for i, e in enumerate(entries)}
            self.loaded_at = time.monotonic()

    def index(self, model_key: str) -> VectorIndex:
        if model_key not in self.indexes:
            idx = VectorIndex(model_key)
            conn = connect()
            idx.rebuild(conn, [e.key for e in self.entries])
            conn.close()
            self.indexes[model_key] = idx
        return self.indexes[model_key]

    def ensure_fresh(self) -> None:
        if time.monotonic() - self.loaded_at > RELOAD_SECONDS:
            self.reload()

    def _pool_mask(self, media: str, safe: bool) -> list[bool]:
        return [
            (media == "all" or e.item.mediaType == media) and not (safe and e.item.profanity)
            for e in self.entries
        ]

    def keyword_rank(self, q: str, mask: list[bool]) -> list[int]:
        """키워드가 하나라도 맞는 짤의 위치(점수순)."""
        terms = [t for t in norm(q).split(" ") if t]
        # "~할 때" 같은 문장형 검색어에서 한 글자 단어(때, 걸, 좀...)는 거의 모든 짤에 걸리므로 뺀다
        if len(terms) > 1:
            terms = [t for t in terms if len(t) > 1] or terms
        phrase = norm(q)
        scored = []
        for i, e in enumerate(self.entries):
            if not mask[i]:
                continue
            score = 0.0
            matched = 0
            for term in terms:
                hit = False
                for text, weight in e.fields:
                    if term in text:
                        score += weight
                        hit = True
                if term in e.tag_set:
                    score += 1.0  # 태그 완전 일치 가산
                matched += hit
            if matched == 0:
                continue
            score *= matched / len(terms)  # 모든 단어가 맞을수록 우대
            if len(terms) > 1 and phrase in e.fields[0][0]:
                score += 3.0  # 제목에 구절 그대로
            scored.append((score, e.item.id, i))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [i for _, _, i in scored]

    def vector_rank(self, index: VectorIndex, q: str, mask: list[bool]) -> list[int]:
        scores = index.query_scores(q)
        scores = np.where(np.array(mask, dtype=bool), scores, -2.0)
        top = np.argsort(-scores)[:VECTOR_TOP]
        return [int(i) for i in top if scores[i] > -1.0]

    def search(self, q: str, media: str, safe: bool, mode: str, model_key: str) -> tuple[list[Entry], str, str | None]:
        """(결과, 실제 방식, 모델)."""
        self.ensure_fresh()
        mask = self._pool_mask(media, safe)
        if not q.strip():
            return [e for e, ok in zip(self.entries, mask) if ok], "recent", None

        index = self.index(model_key) if mode != "keyword" else None
        if index is None or not index.ready:
            return [self.entries[i] for i in self.keyword_rank(q, mask)], "keyword", None

        vec = self.vector_rank(index, q, mask)
        if mode == "vector":
            return [self.entries[i] for i in vec], "vector", model_key

        # hybrid: RRF(Reciprocal Rank Fusion)
        kw = self.keyword_rank(q, mask)
        fused: dict[int, float] = {}
        for rank, i in enumerate(kw):
            fused[i] = fused.get(i, 0.0) + KEYWORD_WEIGHT / (RRF_K + rank + 1)
        for rank, i in enumerate(vec):
            fused[i] = fused.get(i, 0.0) + VECTOR_WEIGHT / (RRF_K + rank + 1)
        order = sorted(fused, key=lambda i: (fused[i], self.entries[i].item.id), reverse=True)
        return [self.entries[i] for i in order], "hybrid", model_key

    def related(self, entry: Entry, n: int, model_key: str) -> list[Item]:
        """비슷한 짤. 임베딩이 있으면 벡터 유사도, 없으면 태그 겹침."""
        index = self.index(model_key)
        i = self.pos.get(entry.item.id)
        if index.ready and i is not None and index.has_vector[i]:
            scores = index.neighbor_scores(i)
            scores[i] = -2.0
            top = np.argsort(-scores)[:n]
            return [self.entries[int(j)].item for j in top if scores[j] > -1.0]
        scored = []
        for e in self.entries:
            if e is entry:
                continue
            overlap = len(entry.tag_set & e.tag_set)
            if overlap:
                scored.append((overlap, e.item.id, e.item))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [it for _, _, it in scored[:n]]


store = Store()
app = FastAPI(title="짤 검색 API")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _load() -> None:
    store.reload()
    store.index(DEFAULT_MODEL).model  # 기본 모델을 미리 올려 첫 검색 지연을 없앤다


@app.get("/api/search", response_model=SearchResponse)
def search(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=100),
    media: Literal["all", "image", "video"] = "all",
    safe: bool = False,
    mode: SearchMode = DEFAULT_MODE,  # type: ignore[assignment]
    model: str = DEFAULT_MODEL,
) -> SearchResponse:
    """q가 비어 있으면 최신순. safe=true면 비속어 포함 짤 제외. mode·model은 비교·평가용."""
    if model not in MODELS:
        raise HTTPException(400, f"모르는 임베딩 모델: {model} (가능: {', '.join(MODELS)})")
    results, used_mode, used_model = store.search(q, media, safe, mode, model)
    return SearchResponse(
        query=q, total=len(results), offset=offset,
        items=[e.item for e in results[offset : offset + limit]],
        mode=used_mode, model=used_model,
    )


@app.get("/api/items/{item_id}", response_model=ItemDetail)
def item_detail(item_id: int, related: int = Query(12, ge=0, le=40)) -> ItemDetail:
    store.ensure_fresh()
    entry = store.by_id.get(item_id)
    if not entry:
        raise HTTPException(404, "짤을 찾을 수 없습니다")
    return ItemDetail(item=entry.item, related=store.related(entry, related, DEFAULT_MODEL))


@app.get("/api/stats")
def stats() -> dict:
    store.ensure_fresh()
    vectors = {}
    for key in MODELS:
        have, total = store.index(key).coverage()
        vectors[key] = {"embedded": have, "total": total}
    return {"count": len(store.entries), "defaultMode": DEFAULT_MODE, "defaultModel": DEFAULT_MODEL,
            "vectors": vectors}


@app.get("/media/{path:path}")
def media(path: str) -> FileResponse:
    target = resolve_media(path)
    if target is None:
        raise HTTPException(404)
    return FileResponse(target, headers={"Cache-Control": "public, max-age=604800"})
