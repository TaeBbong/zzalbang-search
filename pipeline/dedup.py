"""이미지 중복 판정(지각 해시).

같은 짤이 여러 사이트에서 리사이즈·재압축된 채로 돌아다니므로 파일 해시(sha256)로는 못 잡는다.
dHash(64비트)로 후보를 찾고(해밍 거리·가로세로 비율), 128px 흑백으로 줄여 8x8 구역별 픽셀 차이를 비교해
가장 많이 다른 구역도 거의 같을 때만 중복으로 본다. 같은 장면에 자막만 다른 짤(서로 다른 짤)은
dHash로는 같게 나오지만 자막 구역의 차이로 걸러진다. 애매하면 중복으로 보지 않는다(다른 짤을 지우는 것보다
같은 짤이 둘 보이는 편이 낫다).
먼저 수집된(seen_at이 이른) 짤이 원본으로 남고, 나중 것은 media_hash.dup_of에 원본 key가 들어가
ITEMS(분류·검수·노출 대상)에서 빠진다.

triage가 매 회차 시작 전에 update()를 부르므로 따로 돌리지 않아도 된다.

명령:
  run    : 해시가 없는 짤을 처리
  stats  : 현황
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ALL_ITEMS, connect, media_path, now  # noqa: E402

MAX_DISTANCE = 4        # dHash 64비트 중 다른 비트가 이 이하면 후보
MAX_RATIO_DIFF = 0.05   # 가로세로 비율 차이 허용치
MAX_BLOCK_DIFF = 12.0   # 8x8 구역별 평균 픽셀 차이(0~255)의 최댓값 허용치. 재압축·리사이즈 사본은 보통 0~3
GRAY_SIDE = 128


def dhash(path: Path) -> tuple[int, int, int]:
    """(64비트 dHash, 너비, 높이). 애니메이션은 첫 프레임."""
    with Image.open(path) as im:
        im.seek(0)
        w, h = im.size
        small = np.asarray(im.convert("L").resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return value, w, h


def gray(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        im.seek(0)
        small = im.convert("L").resize((GRAY_SIDE, GRAY_SIDE), Image.Resampling.LANCZOS)
    return np.asarray(small, dtype=np.float32)


def max_block_diff(a: np.ndarray, b: np.ndarray, grid: int = 8) -> float:
    """두 흑백 이미지를 grid x grid 구역으로 나눠 구역별 평균 차이 중 최댓값."""
    d = np.abs(a - b)
    n = d.shape[0] // grid
    return float(d[: n * grid, : n * grid].reshape(grid, n, grid, n).mean(axis=(1, 3)).max())


def to_signed(v: int) -> int:
    """SQLite INTEGER(부호 있는 64비트)에 넣을 수 있게."""
    return v - (1 << 64) if v >= 1 << 63 else v


def update(conn, verbose: bool = False) -> dict[str, int]:
    """해시가 없는 짤의 해시를 구하고 중복을 표시한다. {'hashed': n, 'dup': n, 'error': n}"""
    todo = conn.execute(
        f"""SELECT a.key, a.image_path FROM ({ALL_ITEMS}) a
            LEFT JOIN media_hash h ON h.key = a.key
            WHERE h.key IS NULL
            ORDER BY a.seen_at, a.key"""
    ).fetchall()
    counts = {"hashed": 0, "dup": 0, "error": 0}
    if not todo:
        return counts
    path_of = {r["key"]: r["image_path"] for r in conn.execute(f"SELECT key, image_path FROM ({ALL_ITEMS})")}

    # 원본(중복 아님)들의 해시. 새로 처리한 원본도 차례로 더해 같은 회차 안의 중복도 잡는다.
    base = conn.execute(
        "SELECT key, dhash, width, height FROM media_hash WHERE dup_of IS NULL AND dhash IS NOT NULL"
    ).fetchall()
    keys = [r["key"] for r in base]
    hashes = np.array([r["dhash"] for r in base], dtype=np.int64).view(np.uint64)
    ratios = np.array([r["width"] / r["height"] if r["height"] else 0.0 for r in base], dtype=np.float64)

    for n, row in enumerate(todo, 1):
        try:
            h, w, ht = dhash(media_path(row["image_path"]))
        except Exception as e:  # noqa: BLE001 - 깨진 파일은 기록만
            conn.execute(
                "INSERT OR REPLACE INTO media_hash (key, error, updated_at) VALUES (?, ?, ?)",
                (row["key"], repr(e)[:300], now()),
            )
            counts["error"] += 1
            continue
        ratio = w / ht if ht else 0.0
        dup_of = None
        if len(hashes):
            dist = np.bitwise_count(hashes ^ np.uint64(h))
            close = np.nonzero((dist <= MAX_DISTANCE) & (np.abs(ratios - ratio) <= MAX_RATIO_DIFF))[0]
            if len(close):
                mine = gray(media_path(row["image_path"]))
                for i in close[np.argsort(dist[close])]:  # 가까운 후보부터 픽셀로 확인
                    other = path_of.get(keys[int(i)])
                    try:
                        same = other is not None and max_block_diff(mine, gray(media_path(other))) <= MAX_BLOCK_DIFF
                    except Exception:  # noqa: BLE001 - 원본 파일이 사라졌으면 후보에서 뺀다
                        same = False
                    if same:
                        dup_of = keys[int(i)]
                        break
        conn.execute(
            """INSERT OR REPLACE INTO media_hash (key, dhash, width, height, dup_of, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (row["key"], to_signed(h), w, ht, dup_of, now()),
        )
        counts["hashed"] += 1
        if dup_of:
            counts["dup"] += 1
            if verbose:
                print(f"  중복 {row['key']} = {dup_of}", flush=True)
        else:
            keys.append(row["key"])
            hashes = np.append(hashes, np.uint64(h))
            ratios = np.append(ratios, ratio)
        if n % 50 == 0:
            conn.commit()  # 이미지 계산 중 쓰기 잠금을 오래 잡지 않도록 자주 커밋
        if n % 500 == 0:
            print(f"  해시 {n}/{len(todo)}", flush=True)
    conn.commit()
    return counts


def cmd_run(args) -> None:
    conn = connect()
    print(update(conn, args.verbose))


def cmd_stats(args) -> None:
    conn = connect()
    total = conn.execute(f"SELECT COUNT(*) FROM ({ALL_ITEMS})").fetchone()[0]
    r = conn.execute(
        """SELECT COUNT(*) n, SUM(dup_of IS NOT NULL) dup, SUM(error IS NOT NULL) err FROM media_hash"""
    ).fetchone()
    print(f"짤 {total}개, 해시 {r['n']}개, 중복 {r['dup'] or 0}개, 오류 {r['err'] or 0}개")
    for row in conn.execute(
        """SELECT substr(key, 1, instr(key, ':') - 1) src, substr(dup_of, 1, instr(dup_of, ':') - 1) orig,
                  COUNT(*) n
           FROM media_hash WHERE dup_of IS NOT NULL GROUP BY 1, 2 ORDER BY 3 DESC"""
    ):
        print(f"  {row['src']} → {row['orig']}: {row['n']}")


def main() -> None:
    p = argparse.ArgumentParser(description="이미지 중복 판정")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("run")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(func=cmd_run)
    sp = sub.add_parser("stats")
    sp.set_defaults(func=cmd_stats)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
