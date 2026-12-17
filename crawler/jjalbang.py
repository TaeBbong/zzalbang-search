"""jjalbang.today 크롤러.

단계:
  1. sitemap  : 사이트맵에서 짤 ID 목록을 수집해 DB에 등록
  2. pages    : 각 상세 페이지(/jjalview/{id})에서 제목·태그·미디어 URL 파싱
  3. media    : 이미지(움짤은 포스터, 옵션으로 mp4) 다운로드
  4. stats    : 진행 현황 출력

모든 단계는 DB 상태 기반으로 이어서 실행할 수 있다(중단 후 재실행 시 남은 것만 처리).
요청은 단일 연결로 순차 처리하며 요청 사이에 지연을 둔다.
403이 연속으로 반복되면 접근이 차단된 것으로 보고 즉시 중단한다(우회하지 않음).
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

BASE = "https://www.jjalbang.today"
SITEMAP_INDEX = f"{BASE}/sitemap.xml"
USER_AGENT = "zzalbang-search-crawler/0.1 (+personal research)"
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9",
}

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "jjalbang"
DB_PATH = DATA_DIR / "jjalbang.sqlite"
MEDIA_DIR = DATA_DIR / "media"

MAX_CONSECUTIVE_403 = 5
MAX_RETRIES = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS jjal (
    id              INTEGER PRIMARY KEY,
    page_url        TEXT NOT NULL,
    page_status     TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | gone | error
    http_status     INTEGER,
    date_published  TEXT,       -- 사용 안 함(사이트가 요청 시각을 넣음). upload_date를 쓴다
    upload_date     TEXT,       -- YYYY-MM-DD, 파일명에서 추출
    source          TEXT,       -- sitemap | gap(사이트맵에 없던 ID 보완)
    media_type      TEXT,       -- image | video
    image_url       TEXT,       -- 이미지 원본 또는 움짤 포스터
    video_url       TEXT,
    page_fetched_at TEXT,
    error           TEXT,
    media_status    TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | gone | error
    image_path      TEXT,
    image_sha256    TEXT,
    image_bytes     INTEGER,
    video_path      TEXT,
    video_bytes     INTEGER,
    media_fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jjal_page_status ON jjal(page_status);
CREATE INDEX IF NOT EXISTS idx_jjal_media_status ON jjal(media_status);
"""


class BlockedError(RuntimeError):
    """사이트가 접근을 거부하고 있을 때 발생."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def open_db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(jjal)")}
    if "upload_date" not in cols:
        conn.execute("ALTER TABLE jjal ADD COLUMN upload_date TEXT")
        rows = conn.execute(
            "SELECT id, image_url, video_url FROM jjal WHERE page_status='ok'").fetchall()
        conn.executemany(
            "UPDATE jjal SET upload_date=?, date_published=NULL WHERE id=?",
            [(upload_date_from_url(r["video_url"], r["image_url"]), r["id"]) for r in rows],
        )
    if "source" not in cols:
        conn.execute("ALTER TABLE jjal ADD COLUMN source TEXT")
        conn.execute("UPDATE jjal SET source='sitemap'")
    # 원본 사이트의 제목·설명·태그는 저장하지 않는다. 예전에 받아 둔 값은 컬럼째 지운다.
    dropped = [c for c in ("title", "description", "tags", "keywords") if c in cols]
    for col in dropped:
        conn.execute(f"ALTER TABLE jjal DROP COLUMN {col}")
    conn.commit()
    if dropped:
        conn.execute("VACUUM")  # 지운 데이터가 빈 페이지에 남지 않게 파일을 다시 쓴다
        print(f"원본 텍스트 컬럼 삭제: {', '.join(dropped)}")


class PoliteClient:
    """순차 요청 + 지연 + 재시도 + 403 연속 감지."""

    def __init__(self, delay: float):
        self.delay = delay
        self.client = httpx.Client(headers=HEADERS, timeout=30.0, follow_redirects=True)
        self.consecutive_403 = 0
        self._last = 0.0

    def _wait(self) -> None:
        target = self.delay + random.uniform(0, self.delay * 0.5)
        elapsed = time.monotonic() - self._last
        if elapsed < target:
            time.sleep(target - elapsed)
        self._last = time.monotonic()

    def get(self, url: str, accept: str | None = None, referer: str | None = None) -> httpx.Response:
        headers = {}
        if accept:
            headers["Accept"] = accept
        if referer:
            headers["Referer"] = referer  # 글 페이지에서 첨부파일을 받을 때(브라우저와 같은 값)
        backoff = 10.0
        for attempt in range(MAX_RETRIES + 1):
            self._wait()
            try:
                resp = self.client.get(url, headers=headers)
            except httpx.TransportError as e:
                if attempt == MAX_RETRIES:
                    raise
                print(f"  ! 네트워크 오류({e!r}), {backoff:.0f}초 후 재시도", file=sys.stderr)
                time.sleep(backoff)
                backoff *= 2
                continue

            if resp.status_code == 403:
                self.consecutive_403 += 1
                if self.consecutive_403 >= MAX_CONSECUTIVE_403:
                    raise BlockedError(
                        f"403이 {self.consecutive_403}회 연속 발생했습니다. "
                        "사이트가 접근을 막은 것으로 보고 중단합니다."
                    )
                return resp
            self.consecutive_403 = 0

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == MAX_RETRIES:
                    return resp
                wait = backoff
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    wait = max(wait, float(retry_after))
                print(f"  ! HTTP {resp.status_code}, {wait:.0f}초 후 재시도", file=sys.stderr)
                time.sleep(wait)
                backoff *= 2
                continue
            return resp
        raise AssertionError("unreachable")

    def close(self) -> None:
        self.client.close()


# ---------------------------------------------------------------- sitemap


def cmd_sitemap(args: argparse.Namespace) -> None:
    conn = open_db()
    client = PoliteClient(args.delay)
    try:
        resp = client.get(SITEMAP_INDEX, accept="application/xml,text/xml")
        resp.raise_for_status()
        sitemap_urls = [
            u for u in re.findall(r"<loc>([^<]+)</loc>", resp.text) if "sitemap-jjal-" in u
        ]
        print(f"짤 사이트맵 {len(sitemap_urls)}개 발견")

        total_new = 0
        for sm_url in sitemap_urls:
            r = client.get(sm_url, accept="application/xml,text/xml")
            r.raise_for_status()
            ids = [int(i) for i in re.findall(r"/jjalview/(\d+)</loc>", r.text)]
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO jjal (id, page_url, source) VALUES (?, ?, 'sitemap')",
                [(i, f"{BASE}/jjalview/{i}") for i in ids],
            )
            conn.commit()
            new = conn.total_changes - before
            total_new += new
            print(f"  {sm_url.rsplit('/', 1)[-1]}: {len(ids)}개 (신규 {new})")
        print(f"신규 등록 {total_new}개")
    finally:
        client.close()
        conn.close()


def cmd_gaps(args: argparse.Namespace) -> None:
    """사이트맵에 없는 ID(1 ~ 최대 ID)를 pending으로 등록한다.
    사이트맵에서 빠진 실제 게시물이 있어서 보완한다. 삭제 글은 pages 단계에서 gone 처리된다."""
    conn = open_db()
    max_id = conn.execute("SELECT MAX(id) FROM jjal").fetchone()[0] or 0
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO jjal (id, page_url, source) VALUES (?, ?, 'gap')",
        [(i, f"{BASE}/jjalview/{i}") for i in range(1, max_id + 1)],
    )
    conn.commit()
    print(f"1~{max_id} 중 사이트맵에 없던 ID {conn.total_changes - before}개 등록")
    conn.close()


# ---------------------------------------------------------------- pages


DELETED_TITLE_PREFIX = "삭제되었거나 비공개된"
UPLOAD_DATE_RE = re.compile(r"jjalbox_(\d{4})(\d{2})(\d{2})_")


def upload_date_from_url(*urls: str | None) -> str | None:
    """파일명 jjalbox_YYYYMMDD_에서 업로드일을 뽑는다.
    (ld+json의 datePublished는 요청 시각으로 매번 바뀌어 쓸 수 없다)"""
    for url in urls:
        m = UPLOAD_DATE_RE.search(url or "")
        if m:
            return "-".join(m.groups())
    return None


def parse_view(html: str) -> dict | None:
    """상세 페이지 파싱. 짤이 없는(삭제·비공개) 페이지면 None.
    삭제된 글도 HTTP 200으로 대체 페이지(회색 박스 이미지)를 돌려주므로 내용으로 판별한다."""
    soup = BeautifulSoup(html, "lxml")

    title_el = soup.select_one(".view-keyword")
    img_el = soup.select_one("img#image_url")
    video_src = soup.select_one("video.jjalbang_view_image source[src]")
    og_image = soup.select_one('meta[property="og:image"]')

    if not (img_el or video_src):
        return None
    title_text = title_el.get_text(strip=True) if title_el else ""
    if title_text.startswith(DELETED_TITLE_PREFIX):
        return None
    if img_el and not video_src and "box_gray" in img_el.get("src", ""):
        return None

    # 원본 사이트의 제목·설명·태그는 저장하지 않는다(삭제 글 판별에만 제목을 읽는다).
    # 서비스의 제목·태그는 pipeline/triage.py가 이미지만 보고 새로 만든다.
    if video_src:
        media_type = "video"
        video_url = video_src["src"]
        image_url = og_image["content"] if og_image else None
    else:
        media_type = "image"
        video_url = None
        image_url = img_el["src"]

    image_url, video_url = absolutize(image_url), absolutize(video_url)
    return {
        "upload_date": upload_date_from_url(video_url, image_url),
        "media_type": media_type,
        "image_url": image_url,
        "video_url": video_url,
    }


def absolutize(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return BASE + url
    return url


def fetch_page(client: PoliteClient, conn: sqlite3.Connection, jid: int, url: str) -> tuple[str, dict]:
    """상세 페이지 한 건을 받아 DB에 반영하고 (status, fields)를 돌려준다."""
    resp = None
    try:
        resp = client.get(url)
        if resp.status_code == 404:
            status, parsed, err = "gone", None, None
        elif resp.status_code != 200:
            status, parsed, err = "error", None, f"HTTP {resp.status_code}"
        else:
            parsed = parse_view(resp.text)
            status = "ok" if parsed else "gone"
            err = None
    except BlockedError:
        raise
    except Exception as e:  # noqa: BLE001 - 개별 실패는 기록하고 계속
        status, parsed, err = "error", None, repr(e)

    fields = parsed or {}
    conn.execute(
        """UPDATE jjal SET page_status=?, http_status=?, error=?, page_fetched_at=?,
           upload_date=?, media_type=?, image_url=?, video_url=?,
           media_status=CASE WHEN ?='gone' THEN 'gone' ELSE media_status END
           WHERE id=?""",
        (
            status,
            resp.status_code if resp is not None else None,
            err,
            now(),
            fields.get("upload_date"),
            fields.get("media_type"),
            fields.get("image_url"),
            fields.get("video_url"),
            status,
            jid,
        ),
    )
    conn.commit()
    return status, fields | {"_error": err}


def cmd_pages(args: argparse.Namespace) -> None:
    conn = open_db()
    client = PoliteClient(args.delay)
    statuses = ("pending", "error") if args.retry_errors else ("pending",)
    rows = conn.execute(
        f"SELECT id, page_url FROM jjal WHERE page_status IN ({','.join('?' * len(statuses))}) "
        "ORDER BY id DESC" + (" LIMIT ?" if args.limit else ""),
        (*statuses, *([args.limit] if args.limit else [])),
    ).fetchall()
    print(f"상세 페이지 {len(rows)}개 수집 시작 (지연 {args.delay}s, 이미지 같이 받기: {args.with_media})")

    done = 0
    try:
        for row in rows:
            jid = row["id"]
            status, fields = fetch_page(client, conn, jid, row["page_url"])
            media = ""
            if status == "ok" and fields.get("media_type") == "video" and not args.include_video:
                # 움짤(mp4)은 서비스 범위에서 제외: 페이지 정보만 남기고 이미지는 받지 않는다
                conn.execute("UPDATE jjal SET media_status='skipped' WHERE id=?", (jid,))
                conn.commit()
                media = " media=skipped"
            elif status == "ok" and args.with_media:
                media = " media=" + fetch_media(
                    client, conn, jid, fields.get("image_url"), fields.get("video_url"), with_video=False)
            done += 1
            if done % 50 == 0 or args.verbose:
                label = fields.get("_error") or ""
                print(f"  [{done}/{len(rows)}] #{jid} {status}{media} {label}", flush=True)
    except BlockedError as e:
        print(f"\n중단: {e}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\n사용자 중단. 다시 실행하면 이어서 진행합니다.")
    finally:
        client.close()
        conn.close()
    print(f"완료: {done}개 처리")


# ---------------------------------------------------------------- media


def ext_from_url(url: str, default: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix and len(suffix) <= 5 else default


def download(client: PoliteClient, url: str, dest: Path) -> tuple[int, str | None, int]:
    """(http_status, sha256, bytes). 성공 시에만 파일을 쓴다."""
    resp = client.get(url, accept="image/avif,image/webp,image/*,video/*,*/*;q=0.8")
    if resp.status_code != 200:
        return resp.status_code, None, 0
    body = resp.content
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(dest)
    return 200, hashlib.sha256(body).hexdigest(), len(body)


def fetch_media(client: PoliteClient, conn: sqlite3.Connection, jid: int,
                image_url: str | None, video_url: str | None, with_video: bool) -> str:
    """이미지(움짤은 포스터, 옵션으로 mp4)를 받아 DB에 반영하고 media_status를 돌려준다."""
    bucket = f"{jid // 1000:03d}"
    update: dict = {"media_fetched_at": now()}
    try:
        status = "ok"
        if image_url:
            ext = ext_from_url(image_url, ".jpg")
            rel = Path("media") / bucket / f"{jid}{ext}"
            code, sha, size = download(client, image_url, DATA_DIR / rel)
            if code == 200:
                update |= {"image_path": rel.as_posix(), "image_sha256": sha, "image_bytes": size}
            else:
                status = "gone" if code == 404 else "error"
                update["error"] = f"image HTTP {code}"
        else:
            status = "gone"

        if status == "ok" and with_video and video_url:
            rel = Path("media") / bucket / f"{jid}.mp4"
            code, _, size = download(client, video_url, DATA_DIR / rel)
            if code == 200:
                update |= {"video_path": rel.as_posix(), "video_bytes": size}
            else:
                update["error"] = f"video HTTP {code}"
    except BlockedError:
        raise
    except Exception as e:  # noqa: BLE001
        status = "error"
        update["error"] = repr(e)

    update["media_status"] = status
    cols = ", ".join(f"{k}=?" for k in update)
    conn.execute(f"UPDATE jjal SET {cols} WHERE id=?", (*update.values(), jid))
    conn.commit()
    return status


def cmd_media(args: argparse.Namespace) -> None:
    conn = open_db()
    client = PoliteClient(args.delay)
    statuses = ("pending", "error") if args.retry_errors else ("pending",)
    if args.include_video:
        # 이전에 건너뛴 움짤도 다시 대상으로
        statuses = (*statuses, "skipped")
    video_cond = "" if args.include_video else " AND media_type='image'"
    rows = conn.execute(
        f"""SELECT id, media_type, image_url, video_url FROM jjal
            WHERE page_status='ok' AND media_status IN ({','.join('?' * len(statuses))}){video_cond}
            ORDER BY id DESC""" + (" LIMIT ?" if args.limit else ""),
        (*statuses, *([args.limit] if args.limit else [])),
    ).fetchall()
    print(f"미디어 {len(rows)}개 다운로드 시작 (움짤 mp4 포함: {args.with_video})")

    done = 0
    try:
        for row in rows:
            status = fetch_media(client, conn, row["id"], row["image_url"], row["video_url"], args.with_video)
            done += 1
            if done % 50 == 0 or args.verbose:
                print(f"  [{done}/{len(rows)}] #{row['id']} {status}", flush=True)
    except BlockedError as e:
        print(f"\n중단: {e}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\n사용자 중단. 다시 실행하면 이어서 진행합니다.")
    finally:
        client.close()
        conn.close()
    print(f"완료: {done}개 처리")


# ---------------------------------------------------------------- stats


def cmd_stats(args: argparse.Namespace) -> None:
    conn = open_db()
    total = conn.execute("SELECT COUNT(*) FROM jjal").fetchone()[0]
    print(f"전체 ID: {total}")
    for col in ("page_status", "media_status", "media_type"):
        rows = conn.execute(f"SELECT {col}, COUNT(*) FROM jjal GROUP BY {col} ORDER BY 2 DESC").fetchall()
        print(f"{col}: " + ", ".join(f"{r[0]}={r[1]}" for r in rows))
    size = conn.execute("SELECT COALESCE(SUM(image_bytes),0)+COALESCE(SUM(video_bytes),0) FROM jjal").fetchone()[0]
    print(f"다운로드 용량: {size / 1024 / 1024:.1f} MB")
    conn.close()


def main() -> None:
    p = argparse.ArgumentParser(description="jjalbang.today 크롤러")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--delay", type=float, default=1.5, help="요청 간 최소 지연(초)")
        sp.add_argument("--limit", type=int, default=0, help="처리 개수 제한(0=전체)")
        sp.add_argument("--retry-errors", action="store_true", help="error 상태도 다시 시도")
        sp.add_argument("-v", "--verbose", action="store_true")

    sp = sub.add_parser("sitemap", help="사이트맵에서 짤 ID 수집")
    sp.add_argument("--delay", type=float, default=1.5)
    sp.set_defaults(func=cmd_sitemap)

    sp = sub.add_parser("gaps", help="사이트맵에 없는 ID 범위 보완 등록")
    sp.set_defaults(func=cmd_gaps)

    sp = sub.add_parser("pages", help="상세 페이지 메타데이터 수집")
    common(sp)
    sp.add_argument("--with-media", action="store_true", help="페이지마다 이미지도 바로 받기")
    sp.add_argument("--include-video", action="store_true", help="움짤(mp4)도 포스터 이미지를 받기(기본: 건너뜀)")
    sp.set_defaults(func=cmd_pages)

    sp = sub.add_parser("media", help="이미지/영상 다운로드")
    common(sp)
    sp.add_argument("--include-video", action="store_true", help="움짤도 대상에 포함(포스터 이미지, 기본: 제외)")
    sp.add_argument("--with-video", action="store_true", help="움짤 mp4 파일도 다운로드(--include-video와 함께)")
    sp.set_defaults(func=cmd_media)

    sp = sub.add_parser("stats", help="진행 현황")
    sp.set_defaults(func=cmd_stats)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
