"""Silent screencast of day 28: advent hub with the day 28 entry, then the day 28 report."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
OUT = BASE / "rec"
FRAMES = BASE / "frames28"
HUB_URL = os.environ.get("HUB_URL", "http://127.0.0.1:8775/")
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


def heading_y(page, text: str) -> float:
    return page.evaluate(
        """(t) => {
          const hs = [...document.querySelectorAll('#report h1, #report h2, #report h3')];
          const h = hs.find(e => e.innerText.trim().startsWith(t));
          if (!h) return -1;
          return h.getBoundingClientRect().top + window.scrollY - 70;
        }""",
        text,
    )


def scroll_to_heading(page, text: str, dur_ms: int = 2600) -> None:
    y = heading_y(page, text)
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

        nav28 = page.locator("#nav button", has_text="День 28").first
        target = nav28.evaluate("e => e.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.62")
        page.evaluate(SMOOTH, [target, 2800])
        mark("nav scrolled to day 28")
        page.wait_for_timeout(1500)
        box = nav28.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=25)
        page.wait_for_timeout(500)
        nav28.click()
        page.wait_for_selector("main h2:has-text('День 28')", timeout=15000)
        page.wait_for_selector("#report table", timeout=15000)
        mark("day 28 page opened")
        page.evaluate(SMOOTH, [0, 1500])
        page.screenshot(path=str(FRAMES / "01-top.png"))
        page.wait_for_timeout(6000)

        scroll_to_heading(page, "Живой прогон на ПК автора")
        mark("live run section")
        page.screenshot(path=str(FRAMES / "02-live.png"))
        page.wait_for_timeout(7000)

        scroll_to_heading(page, "Контрольные вопросы, полный контекст")
        mark("control questions")
        page.screenshot(path=str(FRAMES / "03-controls.png"))
        page.wait_for_timeout(9000)

        scroll_to_heading(page, "Урезанный контекст")
        mark("reduced context")
        page.screenshot(path=str(FRAMES / "04-reduced.png"))
        page.wait_for_timeout(8000)

        scroll_to_heading(page, "Ловушки")
        mark("traps")
        page.screenshot(path=str(FRAMES / "05-traps.png"))
        page.wait_for_timeout(7000)

        scroll_to_heading(page, "Сравнение с облачной моделью")
        mark("cloud comparison")
        page.screenshot(path=str(FRAMES / "06-cloud.png"))
        page.wait_for_timeout(9000)

        scroll_to_heading(page, "Вывод")
        mark("conclusion")
        page.screenshot(path=str(FRAMES / "07-conclusion.png"))
        page.wait_for_timeout(10000)
        mark("end")

        video = page.video
        context.close()
        browser.close()
        if video is not None:
            src = Path(video.path())
            dst = OUT / "demo-day28-silent.webm"
            if src.exists():
                shutil.copyfile(src, dst)
                print("silent video:", dst, flush=True)
    (BASE / "marks28.json").write_text(json.dumps(MARKS, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
