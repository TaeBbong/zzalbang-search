"""Playwright로 스크린샷 + 동작 확인.

    uv run --with playwright python flutter_app/tool/shots.py [base_url]

결과: flutter_app/screenshots/*.png
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import Page, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3100"
API = "http://localhost:8000"
OUT = Path(__file__).resolve().parent.parent / "screenshots"
OUT.mkdir(exist_ok=True)


def api(path: str) -> dict:
    with urllib.request.urlopen(API + path) as r:
        return json.load(r)


def wait_ready(page: Page, key: str = "eightImages", timeout: int = 20000) -> None:
    page.wait_for_function(
        f"() => window.__zzal && (window.__zzal.{key} || window.__zzal.firstResults)",
        timeout=timeout,
    )
    try:
        page.wait_for_function(f"() => window.__zzal && window.__zzal.{key}", timeout=6000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(800)


def enable_semantics(page: Page) -> None:
    page.evaluate("() => document.querySelector('flt-semantics-placeholder')?.click()")
    page.wait_for_timeout(400)


def main() -> None:
    q = "분노"
    first = api(f"/api/search?q={quote(q)}&limit=40")["items"]
    img_item = next(i for i in first if i["mediaType"] == "image")
    latest = api("/api/search?q=&limit=100")["items"]
    meme = next((i for i in latest if i.get("memeName")), latest[0])
    results: dict[str, object] = {}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        logs: list[str] = []

        # 1) 첫 화면(데스크톱)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"))
        page.on("pageerror", lambda e: logs.append(f"[pageerror] {e}"))
        page.goto(BASE + "/")
        wait_ready(page)
        page.screenshot(path=OUT / "01-home-desktop.png")

        # 2) `/` 포커스 → 입력 → Enter 로 검색, 주소 반영 확인
        page.keyboard.press("/")
        page.keyboard.type(q)
        page.keyboard.press("Enter")
        page.wait_for_url("**/?q=*")
        results["url_after_search"] = page.url
        page.evaluate("() => { window.__zzal = {}; }")
        wait_ready(page)
        page.screenshot(path=OUT / "02-search-desktop.png")

        # 3) 카드 hover 오버레이
        page.mouse.move(24 + 120, 120 + 140)
        page.wait_for_timeout(500)
        page.screenshot(path=OUT / "03-search-hover-desktop.png")

        # 4) 카드 클릭 → 상세(주소 /jjal/:id)
        page.mouse.click(24 + 120, 120 + 140)
        page.wait_for_url("**/jjal/*")
        results["url_detail"] = page.url
        page.wait_for_timeout(1500)
        page.screenshot(path=OUT / "04-detail-desktop.png")

        # 5) Esc로 닫기
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        results["url_after_esc"] = page.url

        # 6) 무한 스크롤: 첫 화면(최신순)에서 끝까지 스크롤
        page.goto(BASE + "/")
        wait_ready(page)
        before = page.evaluate("() => performance.getEntriesByType('resource').filter(r => r.name.includes('/api/search')).length")
        for _ in range(12):
            page.mouse.wheel(0, 2500)
            page.wait_for_timeout(250)
        page.wait_for_timeout(1000)
        after = page.evaluate("() => performance.getEntriesByType('resource').filter(r => r.name.includes('/api/search')).length")
        results["infinite_scroll_search_calls"] = [before, after]
        page.screenshot(path=OUT / "05-home-scrolled-desktop.png")
        ctx.close()

        # 7) 상세 딥링크 새로고침 + 이미지 복사(클립보드에 PNG가 들어가는지)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
        page = ctx.new_page()
        page.on("console", lambda m: logs.append(f"[{m.type}] {m.text}"))
        page.goto(f"{BASE}/jjal/{img_item['id']}?q={quote(q)}")
        wait_ready(page)
        page.reload()
        wait_ready(page)
        page.screenshot(path=OUT / "06-detail-deeplink-desktop.png")
        enable_semantics(page)
        btn = page.get_by_role("button", name="이미지 복사").first
        btn.click()
        page.wait_for_timeout(1500)
        clip = page.evaluate(
            """async () => {
                const items = await navigator.clipboard.read();
                const out = [];
                for (const it of items) for (const t of it.types) {
                    const b = await it.getType(t); out.push([t, b.size]);
                }
                if (out.length) {
                  const b = await items[0].getType(out[0][0]);
                  const bmp = await createImageBitmap(b);
                  out.push(['dims', bmp.width + 'x' + bmp.height]);
                }
                return out;
            }"""
        )
        results["clipboard_after_copy"] = clip
        results["expected_dims"] = f"{img_item['width']}x{img_item['height']}"
        page.screenshot(path=OUT / "07-detail-copied-toast.png")
        ctx.close()

        # 8) 밈 이름·이럴 때 쓰세요·감정 칩이 있는 상세, 감정 칩 누르면 검색
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.goto(f"{BASE}/jjal/{meme['id']}")
        wait_ready(page)
        page.screenshot(path=OUT / "08-detail-meme-desktop.png")
        if meme.get("emotions"):
            enable_semantics(page)
            page.get_by_role("button", name=meme["emotions"][0]).first.click()
            page.wait_for_url("**/?q=*")
            results["url_after_emotion_chip"] = page.url
        ctx.close()

        # 9) 모바일
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True,
        )
        page = ctx.new_page()
        page.goto(f"{BASE}/?q={quote(q)}")
        wait_ready(page)
        page.screenshot(path=OUT / "09-search-mobile.png")
        page.goto(f"{BASE}/")
        wait_ready(page)
        page.screenshot(path=OUT / "10-home-mobile.png")
        page.goto(f"{BASE}/jjal/{img_item['id']}?q={quote(q)}")
        wait_ready(page)
        page.screenshot(path=OUT / "11-detail-mobile.png")
        page.mouse.move(195, 600)
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(600)
        page.screenshot(path=OUT / "11b-detail-mobile-scrolled.png")
        page.goto(f"{BASE}/?q={quote('존재하지않는검색어zz')}")
        page.wait_for_timeout(2500)
        page.screenshot(path=OUT / "12-empty-mobile.png")
        ctx.close()

        browser.close()

    print(json.dumps(results, ensure_ascii=False, indent=2))
    errs = [l for l in logs if "error" in l.lower()]
    print("console errors:", json.dumps(errs[:20], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
