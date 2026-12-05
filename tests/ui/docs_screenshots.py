"""Screenshots of the panel for the READMEs, in English and Czech.

    python3 tests/ui/docs_screenshots.py [--chrome PATH]

Writes docs/panel-preview.png (English, README.md) and docs/panel-nahled.png
(Czech, README.cs.md). Uses the same mocked `hass` as run_panel_demo.py.
"""

import argparse
import asyncio
import http.server
import os
from pathlib import Path
import sys
import threading

from playwright.async_api import async_playwright

from run_panel_demo import Handler

DOCS = Path(__file__).resolve().parents[2] / "docs"
SHOTS = {"en": ("en-US", DOCS / "panel-preview.png"), "cs": ("cs-CZ", DOCS / "panel-nahled.png")}


async def shoot(browser, url: str, lang: str) -> None:
    locale, out = SHOTS[lang]
    page = await browser.new_page(viewport={"width": 1280, "height": 900}, locale=locale, device_scale_factor=1)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.goto(f"{url}?lang={lang}&seed=1")
    await page.wait_for_timeout(300)
    panel = page.locator("stats-cleaner-panel")
    entity = panel.locator("#entity")
    await entity.fill("sensor.wind")
    await entity.press("Enter")
    await page.wait_for_timeout(400)

    box = await panel.locator("#canvas").bounding_box()
    y = box["y"] + 150
    x1, x2 = box["x"] + box["width"] * 0.50, box["x"] + box["width"] * 0.66
    await page.mouse.move(x1, y)
    await page.mouse.down()
    await page.mouse.move(x2, y, steps=8)
    await page.mouse.up()
    await panel.locator("#above").fill("30")
    await panel.locator("#actions button").first.click()  # Preview
    await page.wait_for_timeout(300)
    await page.mouse.move(box["x"] + box["width"] * 0.59, box["y"] + 230)  # tooltip on the spike
    await page.wait_for_timeout(200)
    await page.screenshot(path=str(out), full_page=True)
    await page.close()
    if errors:
        raise RuntimeError(f"{lang}: JS errors {errors}")
    print("wrote", out)


async def main(chrome: str | None) -> int:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    async with async_playwright() as p:
        for lang, (locale, _out) in SHOTS.items():
            # datetime-local fields follow the browser UI language, not the page locale
            env = {**os.environ, "LANG": f"{locale.replace('-', '_')}.UTF-8", "LANGUAGE": locale.split("-")[0]}
            browser = await p.chromium.launch(executable_path=chrome, args=[f"--lang={locale}"], env=env)
            await shoot(browser, url, lang)
            await browser.close()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", help="path to a Chrome/Chromium binary (default: Playwright's Chromium)")
    sys.exit(asyncio.run(main(ap.parse_args().chrome)))
