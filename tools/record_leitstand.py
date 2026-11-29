#!/usr/bin/env python3
"""Screen recording of the Leitstand website (about one minute, at a person's pace) for a demo video.

    cd leitstand/frontend && npm run build -- --mode public && npx vite preview --port 4173   (the Vercel build)
    python tools/record_leitstand.py --url http://localhost:4173/ --out out/leitstand_demo.mp4

Drives a real Chromium with Playwright through every feature (3D site map, ladder details, walls,
the second map, the simulated tour, results and exports, ladder register, tours view) with a
visible mouse pointer, and writes the video plus a chapter list (<out>.chapters.md) with the second
each feature starts at, for cutting. Needs: pip install playwright && python -m playwright install chromium.
"""
from __future__ import annotations

import argparse
import asyncio
import shutil
import time
from pathlib import Path

POINTER = """
(() => {
  if (window.__pointer) return; window.__pointer = true;
  const make = () => {
    const p = document.createElement('div');
    p.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24"><path d="M3 2l7 19 2.6-7.4L20 11z" fill="white" stroke="black" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    Object.assign(p.style, {position: 'fixed', left: '0px', top: '0px', zIndex: 2147483647, pointerEvents: 'none', transform: 'translate(-3px,-2px)'});
    document.body.appendChild(p);
    document.addEventListener('mousemove', e => { p.style.left = e.clientX + 'px'; p.style.top = e.clientY + 'px'; }, true);
    document.addEventListener('mousedown', e => {
      const r = document.createElement('div');
      Object.assign(r.style, {position: 'fixed', left: (e.clientX - 18) + 'px', top: (e.clientY - 18) + 'px', width: '36px', height: '36px',
        borderRadius: '50%', border: '3px solid rgba(255,140,0,0.9)', zIndex: 2147483646, pointerEvents: 'none',
        transition: 'transform 0.45s ease-out, opacity 0.45s ease-out'});
      document.body.appendChild(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.8)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 500);
    }, true);
  };
  if (document.body) make(); else document.addEventListener('DOMContentLoaded', make);
})();
"""


class Director:
    def __init__(self, page, t0: float):
        self.page, self.t0, self.chapters = page, t0, []
        self.x, self.y = 960, 540

    def chapter(self, name: str) -> None:
        self.chapters.append((time.monotonic() - self.t0, name))
        print(f"{self.chapters[-1][0]:5.1f} s  {name}", flush=True)

    async def move(self, x: float, y: float, steps: int = 28) -> None:
        await self.page.mouse.move(x, y, steps=steps)
        self.x, self.y = x, y

    async def click(self, locator, pause: float = 0.35) -> None:
        box = await locator.bounding_box()
        await self.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        await self.page.wait_for_timeout(int(pause * 1000))
        await self.page.mouse.down()
        await self.page.mouse.up()

    async def drag(self, x0, y0, x1, y1, steps: int = 45) -> None:
        await self.move(x0, y0)
        await self.page.mouse.down()
        await self.page.mouse.move(x1, y1, steps=steps)
        await self.page.mouse.up()
        self.x, self.y = x1, y1

    async def wait(self, s: float) -> None:
        await self.page.wait_for_timeout(int(s * 1000))


async def record(url: str, out: Path, width: int, height: int) -> None:
    from playwright.async_api import async_playwright
    tmp = out.parent / (out.stem + "_raw")
    shutil.rmtree(tmp, ignore_errors=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"])
        ctx = await browser.new_context(viewport={"width": width, "height": height}, record_video_dir=str(tmp),
                                        record_video_size={"width": width, "height": height})
        await ctx.add_init_script(POINTER)
        page = await ctx.new_page()
        t0 = time.monotonic()
        d = Director(page, t0)
        await page.goto(url, wait_until="networkidle")
        await d.wait(2.0)
        canvas = page.locator("canvas").first
        cb = await canvas.bounding_box()
        cx, cy = cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2

        d.chapter("3D site map: turn and zoom")
        await d.drag(cx - 160, cy + 40, cx + 120, cy + 10)
        await d.wait(0.6)
        await d.move(cx, cy)
        for _ in range(6):
            await page.mouse.wheel(0, -120)
            await d.wait(0.18)
        await d.wait(1.0)
        await page.get_by_role("button", name="Kamera zurücksetzen").click()
        await d.wait(1.2)

        d.chapter("Ladder details: L3 (leaning ladder, 82 deg)")
        await d.click(page.get_by_role("button", name="L3").first)
        await d.wait(2.6)
        await d.click(page.get_by_role("button", name="Leiter fokussieren"))
        await d.wait(2.4)
        await d.click(page.get_by_role("button", name="Seitenbereich schließen"))
        await d.wait(0.8)

        d.chapter("Walls: transparency")
        slider = page.locator("input[type=range]").first
        sb = await slider.bounding_box()
        y = sb["y"] + sb["height"] / 2
        await d.drag(sb["x"] + 0.2 * sb["width"], y, sb["x"] + 0.95 * sb["width"], y)
        await d.wait(1.0)
        await d.drag(sb["x"] + 0.95 * sb["width"], y, sb["x"] + 0.2 * sb["width"], y)
        await d.wait(0.8)

        d.chapter("Second map: hall with ladder defects (12 ladders)")
        select = page.locator("select").first
        await d.click(select, pause=0.2)
        await select.select_option(label="Halle mit Leiterschäden")
        await d.wait(3.2)
        await d.click(select, pause=0.2)
        await select.select_option(label="Halle und Nebenräume")
        await d.wait(2.0)

        d.chapter("Simulated tour: the B2 inspects ladder by ladder")
        await d.click(page.get_by_role("button", name="Simulierten Rundgang starten"))
        await d.move(cx + 300, cy + 200, steps=40)
        await d.wait(13.0)

        d.chapter("Results: CSV, JSON, all PDFs")
        await d.click(page.get_by_role("button", name="Ergebnisse anzeigen"))
        await d.wait(1.8)
        for name in ("CSV", "JSON", "Alle PDFs"):
            loc = page.get_by_role("link", name=name).or_(page.get_by_role("button", name=name)).first
            if await loc.count():
                b = await loc.bounding_box()
                await d.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=18)
                await d.wait(0.6)
        d.chapter("Finding of one ladder: L4")
        await d.click(page.get_by_role("button", name="L4").first)
        await d.wait(3.5)

        d.chapter("Ladder register: results and actions")
        await d.click(page.get_by_role("link", name="Leiterregister").or_(page.get_by_role("button", name="Leiterregister")).first)
        await d.wait(2.5)
        status = page.locator("select").first
        if await status.count():
            await d.click(status, pause=0.2)
            try:
                await status.select_option(label="Nicht in Ordnung")
            except Exception:                                     # noqa: BLE001: not a select here
                pass
            await d.wait(2.0)
            try:
                await status.select_option(index=0)
            except Exception:                                     # noqa: BLE001
                pass
            await d.wait(1.0)
        row = page.get_by_text("105502").first
        if await row.count():
            await d.click(row)
            await d.wait(3.0)
            await page.keyboard.press("Escape")
            await d.wait(0.8)

        d.chapter("Tours: status, battery, localisation")
        await d.click(page.get_by_role("link", name="Rundgänge").or_(page.get_by_role("button", name="Rundgänge")).first)
        await d.wait(4.5)
        d.chapter("end")
        video = page.video
        await ctx.close()
        raw = Path(await video.path())
        await browser.close()
    to_mp4(raw, out)
    lines = ["# Chapters (seconds into the video)", ""]
    lines += [f"- {t:5.1f} s  {name}" for t, name in d.chapters]
    out.with_suffix(".chapters.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy(raw, out.with_suffix(".webm"))
    shutil.rmtree(tmp, ignore_errors=True)


def to_mp4(src: Path, dst: Path) -> None:
    """webm -> mp4 with OpenCV (no ffmpeg needed)."""
    import cv2
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    vw = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"avc1"), fps, (w, h))
    if not vw.isOpened():
        vw = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        vw.write(frame)
        n += 1
    vw.release()
    print(f"{dst}: {n} frames at {fps:.0f} fps")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:4173/")
    ap.add_argument("--out", default="out/leitstand_demo.mp4")
    ap.add_argument("--size", default="1920x1080")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.split("x"))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(record(a.url, out, w, h))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
