"""커뮤니티 인기글 짤 수집기.

지원 소스
  dc       : 디시인사이드 실시간 베스트(dcbest). 이미지는 글의 "첨부파일" 다운로드 링크로 받는다
  ruliweb  : 루리웹 유머 베스트

수집 원칙
  - 매 요청 전에 그 사이트의 robots.txt(RFC 9309, * 와 $ 패턴 포함)를 확인하고 막힌 경로는 요청하지 않는다
  - User-Agent는 수집기임을 밝힌 값을 그대로 쓴다(브라우저로 위장하지 않음)
  - 요청은 소스별 단일 연결로 순차 처리하고 요청 사이에 지연을 둔다
  - 보안 검사(Cloudflare 등) 페이지나 403이 반복되면 접근이 막힌 것으로 보고 즉시 중단한다(우회하지 않음)
  - 원본 글의 제목·본문은 저장하지 않는다. 출처 URL, 추천 수, 작성 시각만 남긴다
    (제목·태그·설명은 pipeline/triage.py가 이미지만 보고 새로 만든다)
  - 움짤(애니메이션)과 너무 작은 이미지는 받기만 하고 제외(skipped) 처리한다

아카라이브·더쿠는 자동 수집기에 보안 검사(Cloudflare challenge)를 걸어 두어 지원하지 않는다.
에펨코리아·X·Reddit은 robots.txt가 일반 수집기를 막고, 스레드·인스타그램은 약관상 자동 수집을 금지한다.

명령:
  crawl [--source dc,ruliweb] [--pages N] [--max-posts N] [--every 분]  : 목록 → 글 → 이미지 순서로 수집
  stats                                                                : 현황
"""

from __future__ import annotations

import argparse
import hashlib
import io
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from common import COMMUNITY_DIR, open_community_db  # noqa: E402
from jjalbang import USER_AGENT, BlockedError, PoliteClient, now  # noqa: E402

KST = timezone(timedelta(hours=9))
UA_TOKEN = USER_AGENT.split("/")[0]  # robots.txt 그룹 매칭에 쓰는 제품 토큰
MIN_SIDE = 150                       # 이보다 작은 이미지는 아이콘·이모티콘으로 보고 제외
IMAGE_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "BMP": ".bmp"}
CHALLENGE_MARKERS = ("Just a moment", "cf-chl", "challenge-platform", "보안 검사")


# ---------------------------------------------------------------- robots.txt


def _pattern_regex(path: str) -> re.Pattern:
    anchored = path.endswith("$")
    body = re.escape(path[:-1] if anchored else path).replace(r"\*", ".*")
    return re.compile(body + ("$" if anchored else ""))


class Robots:
    """RFC 9309 robots.txt 판정. 사이트별로 한 번 받아 캐시한다.
    - 200: 규칙 적용 / 4xx: 제한 없음 / 5xx·네트워크 오류: 전부 막힌 것으로 본다"""

    def __init__(self, client: PoliteClient):
        self.client = client
        self.cache: dict[str, list[tuple[bool, str, re.Pattern]] | None] = {}

    def _load(self, origin: str) -> list[tuple[bool, str, re.Pattern]] | None:
        """규칙 목록. None이면 전부 막힘."""
        try:
            resp = self.client.get(origin + "/robots.txt", accept="text/plain,*/*")
        except BlockedError:
            raise
        except Exception:  # noqa: BLE001
            return None
        if 400 <= resp.status_code < 500:
            return []
        if resp.status_code != 200:
            return None
        return self._parse(resp.text)

    @staticmethod
    def _parse(text: str) -> list[tuple[bool, str, re.Pattern]]:
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        in_rules = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            field, value = (s.strip() for s in line.split(":", 1))
            field = field.lower()
            if field == "user-agent":
                if in_rules:  # 규칙 뒤에 나온 user-agent는 새 그룹의 시작
                    groups.append((agents, rules))
                    agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif field in ("allow", "disallow"):
                in_rules = True
                if value:  # 빈 Disallow는 "제한 없음"이라 규칙으로 넣지 않는다
                    rules.append((field == "allow", value))
            elif field != "sitemap":
                in_rules = True  # crawl-delay 등 그룹 안의 다른 필드도 user-agent 나열이 끝났다는 뜻
        if agents:
            groups.append((agents, rules))

        token = UA_TOKEN.lower()
        mine = [r for a, r in groups if token in a]
        chosen = mine or [r for a, r in groups if "*" in a]
        return [(allow, path, _pattern_regex(path)) for rs in chosen for allow, path in rs]

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.cache:
            self.cache[origin] = self._load(origin)
        rules = self.cache[origin]
        if rules is None:
            return False
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        best: tuple[int, bool] | None = None  # (패턴 길이, allow)
        for allow, path, rx in rules:
            if rx.match(target):
                cand = (len(path), allow)
                # 가장 긴 패턴이 이기고, 길이가 같으면 Allow가 이긴다
                if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow):
                    best = cand
        return best is None or best[1]


# ---------------------------------------------------------------- 소스별 파서


@dataclass
class PostRef:
    board: str
    no: str
    url: str
    recommend: int | None
    posted_at: str | None


@dataclass
class PostPage:
    gone: bool
    images: list[str]
    recommend: int | None = None
    posted_at: str | None = None


def _int(text: str | None) -> int | None:
    m = re.search(r"-?\d+", (text or "").replace(",", ""))
    return int(m.group()) if m else None


class DcSource:
    name = "dc"
    boards = ("dcbest",)  # 실시간 베스트

    def list_url(self, board: str, page: int) -> str:
        return f"https://gall.dcinside.com/board/lists/?id={board}&page={page}"

    def post_url(self, board: str, no: str) -> str:
        return f"https://gall.dcinside.com/board/view/?id={board}&no={no}"

    def parse_list(self, html: str, board: str) -> list[PostRef]:
        soup = BeautifulSoup(html, "lxml")
        out = []
        for row in soup.select("tr.ub-content[data-no]"):
            no = row.get("data-no", "")
            if not str(no).isdigit() or "notice" in str(row.get("data-type", "")):
                continue  # 공지·광고·설문
            date_el = row.select_one(".gall_date")
            posted = date_el.get("title") if date_el else None
            rec = row.select_one(".gall_recommend")
            out.append(PostRef(
                board, str(no), self.post_url(board, str(no)),
                _int(rec.get_text()) if rec else None,
                _kst_iso(str(posted), "%Y-%m-%d %H:%M:%S") if posted else None,
            ))
        return out

    def parse_post(self, html: str, url: str) -> PostPage:
        soup = BeautifulSoup(html, "lxml")
        if not soup.select_one(".write_div"):
            return PostPage(gone=True, images=[])
        images = []
        for a in soup.select(".appending_file a[href]"):
            name = a.get_text(strip=True).lower()
            if re.search(r"\.(jpe?g|png|gif|webp|bmp)$", name):
                images.append(urljoin(url, str(a["href"])))
        up = soup.select_one(".up_num")
        date_el = soup.select_one(".gall_date")
        posted = date_el.get("title") if date_el else None
        return PostPage(
            gone=False, images=images,
            recommend=_int(up.get_text()) if up else None,
            posted_at=_kst_iso(str(posted), "%Y-%m-%d %H:%M:%S") if posted else None,
        )


class RuliwebSource:
    name = "ruliweb"
    boards = ("humor",)  # 유머 베스트
    _READ_RE = re.compile(r"/best/board/(\d+)/read/(\d+)")

    def list_url(self, board: str, page: int) -> str:
        return f"https://bbs.ruliweb.com/best/{board}?page={page}"

    def post_url(self, board_id: str, no: str) -> str:
        return f"https://bbs.ruliweb.com/best/board/{board_id}/read/{no}"

    def parse_list(self, html: str, board: str) -> list[PostRef]:
        soup = BeautifulSoup(html, "lxml")
        out, seen = [], set()
        for row in soup.select("tr.table_body"):
            a = row.select_one("a.deco[href]") or row.select_one("td.subject a[href]")
            m = self._READ_RE.search(str(a["href"])) if a else None
            if not m or m.group(2) in seen:  # 광고(장터 등) 행은 주소 형식이 달라 빠진다
                continue
            seen.add(m.group(2))
            rec = row.select_one(".recomd")
            out.append(PostRef(m.group(1), m.group(2), self.post_url(m.group(1), m.group(2)),
                               _int(rec.get_text()) if rec else None, None))
        return out

    def parse_post(self, html: str, url: str) -> PostPage:
        soup = BeautifulSoup(html, "lxml")
        body = soup.select_one(".view_content")
        if not body:
            return PostPage(gone=True, images=[])
        images = []
        for img in body.select("img[src]"):
            src = urljoin(url, str(img["src"]))
            if src not in images:
                images.append(src)
        like = soup.select_one(".like_value")
        reg = soup.select_one(".regdate")
        posted = None
        if reg:
            m = re.search(r"(\d{4})\.(\d{2})\.(\d{2})\s*\((\d{2}):(\d{2}):(\d{2})\)", reg.get_text())
            if m:
                posted = _kst_iso("{}-{}-{} {}:{}:{}".format(*m.groups()), "%Y-%m-%d %H:%M:%S")
        return PostPage(gone=False, images=images, recommend=_int(like.get_text()) if like else None,
                        posted_at=posted)


SOURCES = {s.name: s for s in (DcSource(), RuliwebSource())}


def _kst_iso(text: str, fmt: str) -> str | None:
    try:
        return datetime.strptime(text.strip(), fmt).replace(tzinfo=KST).isoformat()
    except ValueError:
        return None


# ---------------------------------------------------------------- 수집


def check_blocked(resp: httpx.Response) -> None:
    """보안 검사 페이지면 즉시 중단(우회하지 않는다)."""
    if resp.status_code in (403, 429, 503) and any(m in resp.text[:20000] for m in CHALLENGE_MARKERS):
        raise BlockedError(f"보안 검사 페이지가 응답했습니다({resp.status_code} {resp.url}). 우회하지 않고 중단합니다.")


def crawl_lists(conn, client: PoliteClient, robots: Robots, src, pages: int) -> int:
    """목록에서 새 글을 등록한다. 새 글이 없는 페이지를 만나면 그 게시판은 멈춘다."""
    total_new = 0
    for board in src.boards:
        for page in range(1, pages + 1):
            url = src.list_url(board, page)
            if not robots.allowed(url):
                print(f"  [{src.name}] robots.txt가 막은 목록: {url}", flush=True)
                break
            resp = client.get(url)
            check_blocked(resp)
            if resp.status_code != 200:
                print(f"  [{src.name}] 목록 HTTP {resp.status_code}: {url}", flush=True)
                break
            refs = src.parse_list(resp.text, board)
            keys = [f"{src.name}:{ref.board}_{ref.no}" for ref in refs]
            conn.executemany(
                """INSERT INTO post (key, source, board, post_no, url, recommend, posted_at, listed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET recommend=COALESCE(excluded.recommend, recommend)""",
                [(k, src.name, r.board, r.no, r.url, r.recommend, r.posted_at, now()) for k, r in zip(keys, refs)],
            )
            conn.commit()
            new = conn.execute(
                f"SELECT COUNT(*) FROM post WHERE status='pending' AND key IN ({','.join('?' * len(keys))})",
                keys,
            ).fetchone()[0] if keys else 0
            total_new += new
            print(f"  [{src.name}/{board}] {page}쪽: {len(refs)}개 중 미수집 {new}", flush=True)
            if not refs or new == 0:
                break
    return total_new


def download_image(client: PoliteClient, robots: Robots, src_url: str, referer: str) -> dict:
    """이미지 한 장. 결과 필드(status 포함)를 돌려준다."""
    if not robots.allowed(src_url):
        return {"status": "disallowed"}
    resp = client.get(src_url, accept="image/avif,image/webp,image/*,*/*;q=0.8", referer=referer)
    check_blocked(resp)
    if resp.status_code != 200:
        return {"status": "error", "http_status": resp.status_code, "error": f"HTTP {resp.status_code}"}
    data = resp.content
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt, (w, h) = im.format, im.size
            frames = getattr(im, "n_frames", 1)
    except Exception as e:  # noqa: BLE001
        return {"status": "skipped", "http_status": 200, "error": f"이미지 아님: {e!r}"[:200]}
    base = {"http_status": 200, "width": w, "height": h, "bytes": len(data)}
    if frames > 1:
        return base | {"status": "skipped", "error": "애니메이션"}
    if min(w, h) < MIN_SIDE:
        return base | {"status": "skipped", "error": f"너무 작음({w}x{h})"}
    if fmt not in IMAGE_EXT:
        return base | {"status": "skipped", "error": f"지원하지 않는 형식 {fmt}"}
    return base | {"status": "ok", "data": data, "ext": IMAGE_EXT[fmt],
                   "sha256": hashlib.sha256(data).hexdigest()}


def crawl_posts(conn, client: PoliteClient, robots: Robots, src, max_posts: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT key, url FROM post WHERE source=? AND status='pending' ORDER BY listed_at DESC, key DESC LIMIT ?",
        (src.name, max_posts),
    ).fetchall()
    counts: dict[str, int] = {}
    for n, row in enumerate(rows, 1):
        key, url = row["key"], row["url"]
        if not robots.allowed(url):
            conn.execute("UPDATE post SET status='disallowed', fetched_at=? WHERE key=?", (now(), key))
            conn.commit()
            counts["post_disallowed"] = counts.get("post_disallowed", 0) + 1
            continue
        try:
            resp = client.get(url)
            check_blocked(resp)
            if resp.status_code == 404:
                page = PostPage(gone=True, images=[])
            elif resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            else:
                page = src.parse_post(resp.text, url)
        except BlockedError:
            raise
        except Exception as e:  # noqa: BLE001 - 개별 실패는 기록하고 계속
            conn.execute("UPDATE post SET status='error', error=?, fetched_at=? WHERE key=?",
                         (repr(e)[:300], now(), key))
            conn.commit()
            counts["post_error"] = counts.get("post_error", 0) + 1
            continue

        status = "gone" if page.gone else "ok"
        conn.execute(
            """UPDATE post SET status=?, http_status=?, n_images=?, fetched_at=?, error=NULL,
                   recommend=COALESCE(?, recommend), posted_at=COALESCE(?, posted_at) WHERE key=?""",
            (status, resp.status_code, len(page.images), now(), page.recommend, page.posted_at, key),
        )
        for idx, img_url in enumerate(page.images, 1):
            conn.execute("INSERT OR IGNORE INTO image (key, post_key, idx, src_url) VALUES (?, ?, ?, ?)",
                         (f"{key}_{idx}", key, idx, img_url))
        conn.commit()
        counts[f"post_{status}"] = counts.get(f"post_{status}", 0) + 1

        for img in conn.execute("SELECT key, src_url FROM image WHERE post_key=? AND status='pending'",
                                (key,)).fetchall():
            res = download_image(client, robots, img["src_url"], referer=url)
            path = None
            if res["status"] == "ok":
                month = datetime.now(KST).strftime("%Y%m")
                rel = Path("media") / src.name / month / (img["key"].split(":", 1)[1] + res["ext"])
                (COMMUNITY_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
                (COMMUNITY_DIR / rel).write_bytes(res["data"])
                path = rel.as_posix()
            conn.execute(
                """UPDATE image SET status=?, http_status=?, image_path=?, sha256=?, bytes=?, width=?, height=?,
                       error=?, fetched_at=? WHERE key=?""",
                (res["status"], res.get("http_status"), path, res.get("sha256"), res.get("bytes"),
                 res.get("width"), res.get("height"), res.get("error"), now(), img["key"]),
            )
            conn.commit()
            counts[f"img_{res['status']}"] = counts.get(f"img_{res['status']}", 0) + 1
        if n % 20 == 0 or n == len(rows):
            print(f"  [{src.name}] 글 {n}/{len(rows)} {counts}", flush=True)
    return counts


def crawl_once(args) -> None:
    conn = open_community_db()
    try:
        for name in args.sources:
            src = SOURCES[name]
            client = PoliteClient(args.delay)
            robots = Robots(client)
            started = time.monotonic()
            print(f"[{name}] 수집 시작 ({datetime.now(KST):%m-%d %H:%M})", flush=True)
            try:
                new = crawl_lists(conn, client, robots, src, args.pages)
                counts = crawl_posts(conn, client, robots, src, args.max_posts)
                print(f"[{name}] 완료: 새 글 {new}, {counts}, {time.monotonic() - started:.0f}s", flush=True)
            except BlockedError as e:
                print(f"[{name}] 중단: {e}", file=sys.stderr, flush=True)
            finally:
                client.close()
    finally:
        conn.close()


def cmd_crawl(args) -> None:
    args.sources = list(SOURCES) if args.source == "all" else args.source.split(",")
    unknown = [s for s in args.sources if s not in SOURCES]
    if unknown:
        sys.exit(f"모르는 소스: {', '.join(unknown)} (가능: {', '.join(SOURCES)})")
    while True:
        try:
            crawl_once(args)
        except KeyboardInterrupt:
            print("\n사용자 중단. 다시 실행하면 이어서 진행합니다.")
            return
        if not args.every:
            return
        try:
            time.sleep(args.every * 60)
        except KeyboardInterrupt:
            return


def cmd_stats(args) -> None:
    conn = open_community_db()
    for r in conn.execute("SELECT source, status, COUNT(*) n FROM post GROUP BY 1, 2 ORDER BY 1, 2"):
        print(f"글   {r['source']:<8} {r['status']:<10} {r['n']}")
    for r in conn.execute(
        """SELECT p.source, i.status, COUNT(*) n FROM image i JOIN post p ON p.key = i.post_key
           GROUP BY 1, 2 ORDER BY 1, 2"""
    ):
        print(f"이미지 {r['source']:<8} {r['status']:<10} {r['n']}")
    for r in conn.execute(
        "SELECT error, COUNT(*) n FROM image WHERE status='skipped' GROUP BY 1 ORDER BY 2 DESC LIMIT 5"
    ):
        print(f"  제외 사유: {r['error']} x{r['n']}")


def main() -> None:
    p = argparse.ArgumentParser(description="커뮤니티 인기글 짤 수집")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("crawl", help="목록 → 글 → 이미지 수집")
    sp.add_argument("--source", default="all", help=f"쉼표로 구분 ({', '.join(SOURCES)}) 또는 all")
    sp.add_argument("--pages", type=int, default=3, help="게시판별 최대 목록 페이지(새 글이 없으면 일찍 멈춤)")
    sp.add_argument("--max-posts", type=int, default=150, help="소스별 한 번에 받을 최대 글 수")
    sp.add_argument("--delay", type=float, default=2.0, help="요청 간 최소 지연(초)")
    sp.add_argument("--every", type=float, default=0, help="N분마다 반복(0이면 한 번만)")
    sp.set_defaults(func=cmd_crawl)
    sp = sub.add_parser("stats", help="현황")
    sp.set_defaults(func=cmd_stats)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
