"""Silent screencast of day 30: advent hub with the day 30 entry, then the day 30 reports."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
OUT = BASE / "rec"
FRAMES = BASE / "frames30"
HUB_URL = os.environ.get("HUB_URL", "http://127.0.0.1:8776/")
OUT.mkdir(parents=True, exist_ok=True)
FRAMES.mkdir(parents=True, exist_ok=True)
for item in OUT.glob("*.webm"):
    item.unlink()

T0 = time.monotonic()
MARKS: list[dict] = []

SMOOTH = """
async ([target, dur]) => {
  const start = window.scrollY;
  const maxY = document.documentElement.scrollHeight - window.innerHeight;
  const end = Math.max(0, Math.min(target, maxY));
  const t0 = performance.now();
  await new Promise((resolve) => {
    const step = (now) => {
      const p = Math.min(1, (now - t0) / dur);
      const e = p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2;
      window.scrollTo(0, start + (end - start) * e);
      if (p < 1) requestAnimationFrame(step); else resolve();
    };
    requestAnimationFrame(step);
  });
}
"""

CURSOR = """
(() => {
  if (window.__demoCursorInstalled) return;
  window.__demoCursorInstalled = true;
  const install = () => {
    if (!document.body || document.getElementById('__demo_cursor')) return;
    const c = document.createElement('div');
    c.id = '__demo_cursor';
    c.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transform:translate(-3px,-2px);';
    c.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M4 2 L4 19 L8.5 15 L11.5 21.5 L14.5 20 L11.5 13.8 L18 13.5 Z" fill="#111" stroke="#fff" stroke-width="1.4"/></svg>';
    document.body.appendChild(c);
    document.addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install);
  else install();
})();
"""


def mark(name: str) -> None:
    MARKS.append({"t": round(time.monotonic() - T0, 1), "event": name})
    print(f"[{MARKS[-1]['t']:6.1f}s] {name}", flush=True)


def heading_y(page, text: str, last: bool = False) -> float:
    return page.evaluate(
        """([t, last]) => {
          const hs = [...document.querySelectorAll('#report h1, #report h2, #report h3, #offline-report h1, #offline-report h2, #offline-report h3, main h3')];
          const found = hs.filter(e => e.innerText.trim().startsWith(t));
          const h = last ? found[found.length - 1] : found[0];
          if (!h) return -1;
          return h.getBoundingClientRect().top + window.scrollY - 70;
        }""",
        [text, last],
    )


def scroll_to_heading(page, text: str, dur_ms: int = 3000, last: bool = False) -> None:
    y = heading_y(page, text, last)
    if y < 0:
        print("heading not found:", text, flush=True)
        return
    page.evaluate(SMOOTH, [y, dur_ms])


def main() -> None:
    global T0
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            record_video_dir=str(OUT),
            record_video_size={"width": 1280, "height": 800},
            locale="ru-RU",
        )
        context.add_init_script(CURSOR)
        T0 = time.monotonic()
        mark("video starts")
        page = context.new_page()
        page.mouse.move(640, 420)
        page.goto(HUB_URL, wait_until="domcontentloaded")
        page.wait_for_selector("#nav button")
        mark("hub opened")
        page.wait_for_timeout(3000)

        nav30 = page.locator("#nav button", has_text="День 30").first
        target = nav30.evaluate("e => e.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.62")
        page.evaluate(SMOOTH, [target, 2800])
        mark("nav scrolled to day 30")
        page.wait_for_timeout(1500)
        box = nav30.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=25)
        page.wait_for_timeout(500)
        nav30.click()
        page.wait_for_selector("main h2:has-text('День 30')", timeout=15000)
        page.wait_for_selector("#report table", timeout=15000)
        mark("day 30 page opened")
        page.evaluate(SMOOTH, [0, 1500])
        page.screenshot(path=str(FRAMES / "01-top.png"))
        page.wait_for_timeout(6000)

        scroll_to_heading(page, "Правило переключения")
        mark("rule")
        page.screenshot(path=str(FRAMES / "02-rule.png"))
        page.wait_for_timeout(10000)

        page.evaluate(SMOOTH, [heading_y(page, "Правило переключения") + 260, 2500])
        mark("rule lower")
        page.screenshot(path=str(FRAMES / "03-rule-lower.png"))
        page.wait_for_timeout(10000)

        scroll_to_heading(page, "Итог прогона")
        mark("summary")
        page.screenshot(path=str(FRAMES / "04-summary.png"))
        page.wait_for_timeout(10000)

        scroll_to_heading(page, "По запросам")
        mark("requests table")
        page.screenshot(path=str(FRAMES / "05-table.png"))
        page.wait_for_timeout(9000)

        scroll_to_heading(page, "Итог прогона")
        mark("summary again for cost")
        page.screenshot(path=str(FRAMES / "06-cost.png"))
        page.wait_for_timeout(8000)

        scroll_to_heading(page, "Офлайн-прогон")
        mark("offline")
        page.screenshot(path=str(FRAMES / "07-offline.png"))
        page.wait_for_timeout(9000)

        page.evaluate(SMOOTH, [page.evaluate("document.documentElement.scrollHeight"), 3000])
        mark("end of offline report")
        page.screenshot(path=str(FRAMES / "08-end.png"))
        page.wait_for_timeout(9000)
        mark("end")

        video = page.video
        context.close()
        browser.close()
        if video is not None:
            src = Path(video.path())
            dst = OUT / "demo-day30-silent.webm"
            if src.exists():
                shutil.copyfile(src, dst)
                print("silent video:", dst, flush=True)
    (BASE / "marks30.json").write_text(json.dumps(MARKS, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
