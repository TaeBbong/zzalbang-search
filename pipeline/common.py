"""파이프라인 공용: 경로, DB 연결, 스키마.

- 소스 DB는 크롤러 전용이며 여기서는 읽기만 한다.
    data/jjalbang/jjalbang.sqlite    (alias: src)  crawler/jjalbang.py
    data/community/community.sqlite  (alias: comm) crawler/community.py (스키마는 COMMUNITY_SCHEMA)
- 파이프라인 DB(data/pipeline.sqlite)에 분류(triage)·검수(review)·중복(media_hash) 결과를 저장한다.
- 짤은 "소스:ID" 형태의 key로 식별한다(예: "jjalbang:44450", "dc:dcbest_490181_1").
  ITEMS가 모든 소스를 같은 열로 합쳐 보여주므로 triage·embed·api·review는 소스를 몰라도 된다.
- 서비스에 노출하는 정수 ID는 item_id 테이블이 발급한다. jjalbang은 원래 ID를 그대로 쓰고
  (기존 URL과 eval 라벨 유지), 다른 소스는 OTHER_ID_START부터 차례로 받는다.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ZZAL_DATA_DIR", ROOT / "data"))  # 테스트용 데이터 경로 덮어쓰기
PIPELINE_DB = DATA_DIR / "pipeline.sqlite"
JJALBANG_DIR = DATA_DIR / "jjalbang"
JJALBANG_DB = JJALBANG_DIR / "jjalbang.sqlite"
COMMUNITY_DIR = DATA_DIR / "community"
COMMUNITY_DB = COMMUNITY_DIR / "community.sqlite"
# /media/로 내보낼 수 있는 폴더(경로는 DATA_DIR 기준 상대 경로로 다룬다)
MEDIA_ROOTS = (JJALBANG_DIR / "media", COMMUNITY_DIR / "media")
OTHER_ID_START = 10_000_000  # jjalbang 외 소스의 서비스 ID 시작값(jjalbang ID와 겹치지 않게)

# 분류 카테고리. 검수 UI의 드롭다운도 이 순서를 쓴다.
CATEGORIES: dict[str, str] = {
    "situation_meme": "상황·리액션 밈",
    "celebrity_fandom": "연예인 덕질짤",
    "private_person": "일반인 사진",
    "nsfw": "선정적",
    "disturbing": "잔인·혐오감",
    "hate_politics": "혐오·정치·논란",
    "ad_spam": "광고·홍보",
    "low_quality": "저품질",
    "other": "기타(활용 어려움)",
    "refused": "모델 거부",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS triage (
    key            TEXT PRIMARY KEY,          -- 예: jjalbang:44450
    status         TEXT NOT NULL,             -- submitted | done | error
    batch_id       TEXT,
    model          TEXT,
    stage          TEXT,                      -- vision(이미지만 보고 생성). 그 외 값은 재생성 대상
    title          TEXT,                      -- 이미지만 보고 만든 짧은 제목
    tags           TEXT,                      -- JSON 배열: 이미지만 보고 만든 키워드
    verdict        TEXT,                      -- keep | drop | unsure
    category       TEXT,
    person_type    TEXT,
    text_in_image  TEXT,
    summary        TEXT,
    reason         TEXT,
    confidence     REAL,
    profanity      INTEGER,                   -- 1이면 욕설·비속어 포함
    situations     TEXT,                      -- JSON 배열: 쓰기 좋은 상황
    emotions       TEXT,                      -- JSON 배열: 감정·뉘앙스
    queries        TEXT,                      -- JSON 배열: 예상 검색어
    meme_name      TEXT,                      -- 알려진 밈 이름(확실할 때만)
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    error          TEXT,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_triage_status ON triage(status);
CREATE INDEX IF NOT EXISTS idx_triage_verdict ON triage(verdict);

CREATE TABLE IF NOT EXISTS triage_batch (
    batch_id     TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    n_requests   INTEGER NOT NULL,
    collected_at TEXT
);

CREATE TABLE IF NOT EXISTS review (
    key          TEXT PRIMARY KEY,
    decision     TEXT NOT NULL,               -- keep | drop
    category     TEXT,                        -- drop 사유 또는 keep 분류
    note         TEXT,
    reviewed_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_review_decision ON review(decision);

-- 서비스 노출용 정수 ID
CREATE TABLE IF NOT EXISTS item_id (
    key  TEXT PRIMARY KEY,
    id   INTEGER NOT NULL UNIQUE
);

-- 이미지 지각 해시(dHash)와 중복 판정. dup_of가 있으면 먼저 수집된 같은 짤이 있다는 뜻(분류·노출 제외)
CREATE TABLE IF NOT EXISTS media_hash (
    key        TEXT PRIMARY KEY,
    dhash      INTEGER,                    -- 64비트 dHash(부호 있는 정수로 저장)
    width      INTEGER,
    height     INTEGER,
    dup_of     TEXT,
    error      TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_media_hash_dup ON media_hash(dup_of);
"""

# 커뮤니티 수집 DB 스키마. 원본 글 제목·본문은 저장하지 않는다(출처 URL, 추천 수, 작성 시각만).
COMMUNITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS post (
    key          TEXT PRIMARY KEY,         -- 예: dc:dcbest_490181
    source       TEXT NOT NULL,            -- dc | ruliweb
    board        TEXT NOT NULL,
    post_no      TEXT NOT NULL,
    url          TEXT NOT NULL,
    recommend    INTEGER,
    posted_at    TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | gone | error | disallowed
    http_status  INTEGER,
    error        TEXT,
    n_images     INTEGER,
    listed_at    TEXT NOT NULL,
    fetched_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_post_status ON post(status);

CREATE TABLE IF NOT EXISTS image (
    key          TEXT PRIMARY KEY,         -- 예: dc:dcbest_490181_1
    post_key     TEXT NOT NULL,
    idx          INTEGER NOT NULL,
    src_url      TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | skipped | error | disallowed
    http_status  INTEGER,
    image_path   TEXT,                     -- COMMUNITY_DIR 기준 상대 경로
    sha256       TEXT,
    bytes        INTEGER,
    width        INTEGER,
    height       INTEGER,
    error        TEXT,                     -- skipped/error 사유
    fetched_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_image_status ON image(status);
CREATE INDEX IF NOT EXISTS idx_image_post ON image(post_key);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def open_community_db() -> sqlite3.Connection:
    """커뮤니티 수집 DB(쓰기용). 없으면 만든다."""
    COMMUNITY_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(COMMUNITY_DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(COMMUNITY_SCHEMA)
    return conn


def connect() -> sqlite3.Connection:
    """파이프라인 DB에 연결하고 소스 DB들을 읽기 전용으로 붙인다(alias: src, comm)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not COMMUNITY_DB.exists():
        open_community_db().close()  # 아직 수집 전이어도 ITEMS 쿼리가 동작하도록 빈 DB를 만든다
    # uri=True여야 ATTACH에서 ?mode=ro URI가 동작한다
    conn = sqlite3.connect(PIPELINE_DB.resolve().as_uri(), uri=True, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(triage)")}
    for col, typ in (("profanity", "INTEGER"), ("situations", "TEXT"), ("emotions", "TEXT"),
                     ("queries", "TEXT"), ("meme_name", "TEXT"), ("title", "TEXT"), ("tags", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE triage ADD COLUMN {col} {typ}")
    conn.execute("ATTACH DATABASE ? AS src", (JJALBANG_DB.resolve().as_uri() + "?mode=ro",))
    conn.execute("ATTACH DATABASE ? AS comm", (COMMUNITY_DB.resolve().as_uri() + "?mode=ro",))
    return conn


# 모든 소스의 "이미지까지 받은 짤"을 같은 열로 합친 SELECT.
#   key, source, source_id, page_url(출처), media_type, image_path·video_path(DATA_DIR 기준),
#   video_url, upload_date(YYYY-MM-DD), seen_at(수집 시각, 최신순 정렬용)
# 원본 사이트의 제목·태그·본문은 쓰지 않는다. 제목·태그·설명은 모두 triage가 이미지만 보고 새로 만든다.
# page_url(출처)은 신고·삭제 요청 대응을 위해 남긴다.
# 움짤(mp4)은 서비스 범위에서 제외한다(첫 프레임만으로는 분류·설명이 부정확하고 블로그에 붙여넣기 어려움).
ALL_ITEMS = """
SELECT 'jjalbang:' || j.id AS key, 'jjalbang' AS source, CAST(j.id AS TEXT) AS source_id, j.page_url,
       j.media_type, 'jjalbang/' || j.image_path AS image_path,
       CASE WHEN j.video_path IS NOT NULL THEN 'jjalbang/' || j.video_path END AS video_path,
       j.video_url, j.upload_date, j.media_fetched_at AS seen_at
FROM src.jjal j
WHERE j.page_status = 'ok' AND j.media_type = 'image' AND j.media_status = 'ok' AND j.image_path IS NOT NULL
UNION ALL
SELECT i.key, p.source, substr(i.key, instr(i.key, ':') + 1), p.url,
       'image', 'community/' || i.image_path, NULL,
       NULL, substr(p.posted_at, 1, 10), i.fetched_at
FROM comm.image i
JOIN comm.post p ON p.key = i.post_key
WHERE i.status = 'ok' AND i.image_path IS NOT NULL
"""
# 중복(먼저 수집된 같은 짤이 있음)으로 판정된 것을 뺀 짤. 분류·검수·노출은 모두 이것을 쓴다.
ITEMS = f"""
SELECT a.* FROM ({ALL_ITEMS}) a
LEFT JOIN media_hash h ON h.key = a.key
WHERE h.dup_of IS NULL
"""


def media_path(image_path: str) -> Path:
    """ITEMS의 image_path(DATA_DIR 기준 상대 경로)를 실제 파일 경로로."""
    return DATA_DIR / image_path


def resolve_media(path: str) -> Path | None:
    """/media/{path} 요청을 파일로. MEDIA_ROOTS 밖이거나 없으면 None."""
    target = (DATA_DIR / path).resolve()
    for root in MEDIA_ROOTS:
        if target.is_relative_to(root.resolve()) and target.is_file():
            return target
    return None


def assign_ids(conn: sqlite3.Connection, keys: list[str]) -> dict[str, int]:
    """key별 서비스 ID. 없으면 발급한다(jjalbang은 원래 ID, 그 외는 OTHER_ID_START부터)."""
    have = {r["key"]: r["id"] for r in conn.execute("SELECT key, id FROM item_id")}
    missing = [k for k in keys if k not in have]
    if missing:
        next_id = max(OTHER_ID_START,
                      (conn.execute("SELECT MAX(id) FROM item_id WHERE id >= ?", (OTHER_ID_START,))
                       .fetchone()[0] or OTHER_ID_START - 1) + 1)
        rows = []
        for k in missing:
            source, _, sid = k.partition(":")
            if source == "jjalbang" and sid.isdigit():
                rows.append((k, int(sid)))
            else:
                rows.append((k, next_id))
                next_id += 1
        conn.executemany("INSERT INTO item_id (key, id) VALUES (?, ?)", rows)
        conn.commit()
        have.update(rows)
    return {k: have[k] for k in keys}
