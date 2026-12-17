"""검색 품질 평가.

eval/queries.jsonl(라벨링 화면에서 만든 정답)으로 검색 방식·임베딩 모델 조합을 비교한다.
  한 줄 형식: {"query": "...", "relevant": [44444, 44410], "updated_at": "..."}

지표(검색어별 평균)
  Recall@k : 정답 중 상위 k개 안에 든 비율
  MRR      : 첫 정답 순위의 역수(1위면 1, 2위면 0.5)
  nDCG@10  : 정답이 위쪽에 몰려 있을수록 높음

실행:  uv run python eval/run_eval.py [--api http://127.0.0.1:8000] [-k 10]
결과는 화면에 표로 찍고 eval/results/에 마크다운으로도 남긴다.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
QUERIES = ROOT / "queries.jsonl"
RESULTS = ROOT / "results"

# (이름, mode, model)
CONFIGS = [
    ("keyword", "keyword", "bge-m3"),
    ("vector/bge-m3", "vector", "bge-m3"),
    ("vector/qwen3-0.6b", "vector", "qwen3-0.6b"),
    ("hybrid/bge-m3", "hybrid", "bge-m3"),
    ("hybrid/qwen3-0.6b", "hybrid", "qwen3-0.6b"),
]


def load_queries() -> list[dict]:
    if not QUERIES.exists():
        return []
    rows = [json.loads(line) for line in QUERIES.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r.get("relevant")]


def metrics(ranked: list[int], relevant: set[int], k: int) -> dict[str, float]:
    hits = [1 if i in relevant else 0 for i in ranked]
    first = next((n for n, h in enumerate(hits, 1) if h), None)
    dcg = sum(h / math.log2(n + 1) for n, h in enumerate(hits[:10], 1))
    idcg = sum(1 / math.log2(n + 1) for n in range(1, min(len(relevant), 10) + 1))
    return {
        f"recall@{k}": sum(hits[:k]) / len(relevant),
        "recall@40": sum(hits[:40]) / len(relevant),
        "mrr": 1 / first if first else 0.0,
        "ndcg@10": dcg / idcg if idcg else 0.0,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("-k", type=int, default=10)
    p.add_argument("--safe", action="store_true", help="순한 맛(비속어 제외) 조건으로 평가")
    args = p.parse_args()

    queries = load_queries()
    if not queries:
        raise SystemExit(f"{QUERIES}에 정답이 있는 검색어가 없습니다. 라벨링 화면(/label)에서 먼저 만들어 주세요.")

    client = httpx.Client(base_url=args.api, timeout=120)
    stats = client.get("/api/stats").json()
    table: dict[str, dict[str, float]] = {}
    per_query: dict[str, dict[str, float]] = {q["query"]: {} for q in queries}

    for name, mode, model in CONFIGS:
        sums: dict[str, float] = {}
        used_modes = set()
        for q in queries:
            r = client.get("/api/search", params={
                "q": q["query"], "mode": mode, "model": model, "limit": 40,
                **({"safe": "true"} if args.safe else {}),
            }).json()
            used_modes.add(r.get("mode"))
            m = metrics([it["id"] for it in r["items"]], set(q["relevant"]), args.k)
            per_query[q["query"]][name] = m["ndcg@10"]
            for key, v in m.items():
                sums[key] = sums.get(key, 0.0) + v
        table[name] = {key: v / len(queries) for key, v in sums.items()}
        if used_modes != {mode}:
            table[name]["note"] = f"실제 방식 {sorted(used_modes)} (임베딩 부족 시 keyword로 대체됨)"  # type: ignore[assignment]

    cols = [f"recall@{args.k}", "recall@40", "mrr", "ndcg@10"]
    lines = [
        f"# 검색 평가 {datetime.now():%Y-%m-%d %H:%M}",
        "",
        f"- 검색어 {len(queries)}개, 노출 짤 {stats.get('count')}개, 임베딩 현황 {json.dumps(stats.get('vectors'), ensure_ascii=False)}",
        "",
        "| 방식 | " + " | ".join(cols) + " |",
        "|---|" + "---|" * len(cols),
    ]
    for name, row in table.items():
        lines.append(f"| {name} | " + " | ".join(f"{row[c]:.3f}" for c in cols) + " |")
        if "note" in row:
            lines.append(f"|  ↳ {row['note']} |" + " |" * len(cols))
    lines += ["", "## 검색어별 nDCG@10", "", "| 검색어 | " + " | ".join(table) + " |", "|---|" + "---|" * len(table)]
    for q, row in per_query.items():
        lines.append(f"| {q} | " + " | ".join(f"{row.get(n, 0):.2f}" for n in table) + " |")

    report = "\n".join(lines)
    print(report)
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{datetime.now():%Y%m%d-%H%M}.md"
    out.write_text(report + "\n", encoding="utf-8")
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
