"""헤드리스 Chromium에서 첫 로딩 시간 측정(대략).

    uv run --with playwright python flutter_app/tool/perf.py http://localhost:3100 [runs] [--throttle]

지표(ms, 내비게이션 시작 기준):
  firstFrame   Flutter 첫 프레임(flutter-first-frame 이벤트, 스플래시 사라짐)
  firstResults 검색 결과 카드가 처음 그려진 프레임(앱이 window.__zzal에 기록)
  firstImage   첫 짤 이미지가 화면에 나타난 시점
  eightImages  짤 8장이 보인 시점 ≈ 의미 있는 첫 화면
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from urllib.parse import quote, urlparse

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3100"
RUNS = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 5
THROTTLE = "--throttle" in sys.argv
URL = f"{BASE}/?q={quote('분노')}"

JS = """() => ({
  firstFrame: window.__zzalFirstFrame ?? null,
  firstResults: window.__zzal?.firstResults ?? null,
  firstImage: window.__zzal?.firstImage ?? null,
  eightImages: window.__zzal?.eightImages ?? null,
  dcl: performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd,
  renderer: window._flutter?.buildConfig?.builds?.map(b => b.compileTarget + '/' + (b.renderer||'')).join(',') ?? null,
})"""


def main() -> None:
    rows = []
    hosts: Counter[str] = Counter()
    files: dict[str, int] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for i in range(RUNS):
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            if THROTTLE:
                cdp = ctx.new_cdp_session(page)
                cdp.send("Network.enable")
                cdp.send("Network.emulateNetworkConditions", {
                    "offline": False, "latency": 60,
                    "downloadThroughput": 9_000_000 / 8, "uploadThroughput": 1_500_000 / 8,
                })
                cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
            sizes: dict[str, int] = {}

            def on_finished(req, sizes=sizes):
                try:
                    s = req.sizes()
                    sizes[req.url] = s.get("responseBodySize", 0) + s.get("responseHeadersSize", 0)
                except Exception:  # noqa: BLE001
                    pass

            page.on("requestfinished", on_finished)
            page.goto(URL)
            page.wait_for_function("() => window.__zzal && window.__zzal.eightImages", timeout=90000)
            page.wait_for_timeout(500)
            m = page.evaluate(JS)
            rows.append(m)
            if i == 0:
                for u, s in sizes.items():
                    h = urlparse(u).netloc
                    hosts[h] += s
                    path = urlparse(u).path
                    if any(path.endswith(x) for x in (".js", ".mjs", ".wasm", ".ttf", ".otf", ".json", ".bin")):
                        files[u] = s
            ctx.close()
        browser.close()

    def med(k: str) -> float | None:
        vals = [r[k] for r in rows if r[k] is not None]
        return round(statistics.median(vals)) if vals else None

    print(json.dumps({
        "url": URL, "runs": RUNS, "throttle": THROTTLE,
        "renderer": rows[0]["renderer"],
        "median_ms": {k: med(k) for k in ("dcl", "firstFrame", "firstResults", "firstImage", "eightImages")},
        "all": [{k: round(v) if isinstance(v, float) else v for k, v in r.items() if k != "renderer"} for r in rows],
        "bytes_by_host_first_run": dict(hosts),
        "big_files_first_run": {u: s for u, s in sorted(files.items(), key=lambda x: -x[1])[:12]},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
