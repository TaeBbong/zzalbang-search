"""크롤링 상태 점검. 첫 줄에 OK / WARN / FAIL을 출력한다.

판정 기준
  FAIL: 남은 작업이 있는데 최근 활동이 없음(프로세스 종료·멈춤), 로그에 차단 중단 기록
  WARN: 최근 구간 오류율·삭제율이 높음, 속도 저하, 파싱 누락
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "jjalbang" / "jjalbang.sqlite"
LOG = ROOT / "data" / "jjalbang" / "crawl.log"

WINDOW_MIN = 30
STALL_MIN = 10
MIN_RATE_PER_MIN = 10
MAX_ERROR_RATIO = 0.05
MAX_GONE_RATIO = 0.20


def main() -> None:
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True, timeout=30)
    now = datetime.now(timezone.utc)
    since = (now - timedelta(minutes=WINDOW_MIN)).isoformat(timespec="seconds")
    problems: list[tuple[str, str]] = []
    lines: list[str] = []

    def q(sql: str, *args):
        return conn.execute(sql, args).fetchone()

    total = q("SELECT COUNT(*) FROM jjal")[0]
    page_pending = q("SELECT COUNT(*) FROM jjal WHERE page_status='pending'")[0]
    media_pending = q("""SELECT COUNT(*) FROM jjal WHERE page_status='ok' AND media_status='pending'
                         AND media_type='image'""")[0]
    phase = "pages" if page_pending else ("media" if media_pending else "done")
    lines.append(f"phase={phase} total={total} page_pending={page_pending} media_pending={media_pending}")

    # 단계별 최근 구간 통계
    if phase != "done":
        ts_col, st_col = ("page_fetched_at", "page_status") if phase == "pages" else ("media_fetched_at", "media_status")
        # 페이지·이미지를 섞어 받으므로 마지막 활동은 두 시각 중 늦은 쪽
        last = q("SELECT MAX(MAX(COALESCE(page_fetched_at, '')), MAX(COALESCE(media_fetched_at, ''))) FROM jjal")[0] or None
        recent = dict(conn.execute(
            f"SELECT {st_col}, COUNT(*) FROM jjal WHERE {ts_col} >= ? GROUP BY 1", (since,)).fetchall())
        n = sum(recent.values())
        first = q(f"SELECT MIN({ts_col}) FROM jjal WHERE {ts_col} >= ?", since)[0]
        span_min = (now - datetime.fromisoformat(first)).total_seconds() / 60 if first else WINDOW_MIN
        rate = n / max(span_min, 1)
        lines.append(f"last_activity={last} recent{WINDOW_MIN}m={recent} rate={rate:.1f}/min")

        if last is None or datetime.fromisoformat(last) < now - timedelta(minutes=STALL_MIN):
            problems.append(("FAIL", f"{STALL_MIN}분 넘게 진행이 없음 (마지막 활동 {last}) - 프로세스 종료 또는 멈춤"))
        elif n == 0:
            lines.append("이번 단계 진행 없음, 다른 단계(이미지 등) 진행 중")
        elif n >= 20:
            if recent.get("error", 0) / n > MAX_ERROR_RATIO:
                problems.append(("WARN", f"최근 오류율 {recent.get('error', 0)}/{n}"))
            # 빈 ID(gap)는 삭제 글이 많아 사이트맵 출처만 본다
            s_n, s_gone = q(f"""SELECT COUNT(*), COALESCE(SUM({st_col}='gone'), 0) FROM jjal
                                WHERE {ts_col} >= ? AND source='sitemap'""", since)
            if s_n >= 20 and s_gone / s_n > MAX_GONE_RATIO:
                problems.append(("WARN", f"최근 사이트맵 글 삭제(gone) 비율 {s_gone}/{s_n}"))
        # 전체 남은 시간: 요청 수 기준(페이지 1회 + 살아 있는 글이면 이미지 1회)
        req_recent = q("""SELECT (SELECT COUNT(*) FROM jjal WHERE page_fetched_at >= ?)
                               + (SELECT COUNT(*) FROM jjal WHERE media_fetched_at >= ?)""", since, since)[0]
        first_any = q("""SELECT MIN(t) FROM (
                           SELECT MIN(page_fetched_at) t FROM jjal WHERE page_fetched_at >= ?
                           UNION ALL SELECT MIN(media_fetched_at) FROM jjal WHERE media_fetched_at >= ?)""",
                      since, since)[0]
        req_span = (now - datetime.fromisoformat(first_any)).total_seconds() / 60 if first_any else WINDOW_MIN
        req_rate = req_recent / max(req_span, 1)
        # 페이지·이미지를 섞어 받으므로 속도는 전체 요청 수 기준으로 본다
        if req_recent >= 40 and req_rate < MIN_RATE_PER_MIN:
            problems.append(("WARN", f"속도 저하: 요청 {req_rate:.1f}건/분"))
        # 페이지 중 실제 게시물 비율(출처별). 빈 ID(gap)는 삭제 글이 많다
        ok_ratio = {}
        for src in ("sitemap", "gap"):
            ok, done = q("""SELECT SUM(page_status='ok'), SUM(page_status IN ('ok','gone')) FROM jjal
                            WHERE source=?""", src)
            ok_ratio[src] = ok / done if done else (0.98 if src == "sitemap" else 0.6)
        pend = dict(conn.execute(
            "SELECT source, COUNT(*) FROM jjal WHERE page_status='pending' GROUP BY 1").fetchall())
        # 움짤은 이미지를 받지 않으므로 살아 있는 글 중 이미지 비율만큼만 이미지 요청이 생긴다
        img, okn = q("SELECT SUM(media_type='image'), COUNT(*) FROM jjal WHERE page_status='ok'")
        image_ratio = img / okn if okn else 0.55
        remaining_req = sum(n_ * (1 + ok_ratio.get(s, 0.8) * image_ratio) for s, n_ in pend.items()) + media_pending
        if req_rate > 0:
            eta_h = remaining_req / req_rate / 60
            finish = (now + timedelta(hours=eta_h)).astimezone()
            lines.append(f"requests_rate={req_rate:.1f}/min remaining_requests≈{remaining_req:.0f} "
                         f"eta_total={eta_h:.1f}h (완료 예상 {finish:%m-%d %H:%M})")
            lines.append("ok_ratio=" + ", ".join(f"{k}={v:.2f}" for k, v in ok_ratio.items())
                         + f", image_ratio={image_ratio:.2f}")

    # 데이터 품질
    missing = q("""SELECT COUNT(*) FROM jjal WHERE page_status='ok'
                   AND (image_url IS NULL OR (media_type='video' AND video_url IS NULL))""")[0]
    if missing:
        problems.append(("WARN", f"파싱 누락 행 {missing}개 (이미지/영상 URL 없음)"))
    totals = dict(conn.execute("SELECT page_status, COUNT(*) FROM jjal GROUP BY 1").fetchall())
    media = dict(conn.execute("SELECT media_status, COUNT(*) FROM jjal GROUP BY 1").fetchall())
    lines.append(f"page_status={totals} media_status={media}")
    errs = conn.execute("""SELECT error, COUNT(*) FROM jjal WHERE error IS NOT NULL
                           GROUP BY 1 ORDER BY 2 DESC LIMIT 3""").fetchall()
    if errs:
        lines.append("top_errors=" + "; ".join(f"{e} x{c}" for e, c in errs))

    # 로그
    if LOG.exists():
        tail = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
        if any("중단:" in l for l in tail):
            problems.append(("FAIL", "로그에 차단 중단 기록: " + next(l for l in reversed(tail) if "중단:" in l)))
        if any("Traceback" in l for l in tail):
            problems.append(("FAIL", "로그에 Traceback 있음"))
        warns = sum(1 for l in tail if l.strip().startswith("!"))
        if warns:
            lines.append(f"log_warnings(last200)={warns}")
        if tail:
            lines.append(f"log_last={tail[-1].strip()}")

    level = "FAIL" if any(p[0] == "FAIL" for p in problems) else "WARN" if problems else "OK"
    print(level)
    for lvl, msg in problems:
        print(f"[{lvl}] {msg}")
    for l in lines:
        print(l)
    sys.exit(0)


if __name__ == "__main__":
    main()
