"""Run the sidebar panel in headless Chromium against a mocked `hass` (tests/ui/mock.html)
and save screenshots of the main interactions to tests/ui/out/.

Requires Playwright with a Chromium browser:  python3 tests/ui/run_panel_demo.py [--chrome /usr/bin/google-chrome]
Exits non-zero if the page throws a JS error or the expected websocket calls are missing.
"""

import argparse
import asyncio
import http.server
from pathlib import Path
import sys
import threading

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parents[1] / "custom_components" / "stats_cleaner"
OUT = HERE / "out"


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        p = path.split("?")[0]
        if p.startswith("/www/"):
            return str(INTEGRATION) + p
        if p in ("/", "/index.html"):
            return str(HERE / "mock.html")
        return str(HERE) + p

    def log_message(self, *a):
        pass


async def main(chrome: str | None) -> int:
    OUT.mkdir(exist_ok=True)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=chrome) if chrome else await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(url)
        await page.wait_for_timeout(300)
        panel = page.locator("stats-cleaner-panel")
        entity = panel.locator("#entity")
        await entity.fill("sensor.wind")
        await entity.press("Enter")
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(OUT / "1_loaded.png"))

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
        await page.screenshot(path=str(OUT / "2_preview.png"), full_page=True)
        await panel.locator("#actions button.danger").click()  # Delete…
        await panel.locator("#actions button.danger").click()  # Yes, delete
        await page.wait_for_timeout(500)
        await page.screenshot(path=str(OUT / "3_deleted.png"), full_page=True)
        deleted_msg = await panel.locator("#msg").inner_text()
        backup_rows = await panel.locator("#blist tr[data-name]").count()
        backup_ok = backup_rows == 1 and ".jsonl.gz" in deleted_msg

        # Restore the backup: preview, then confirm, and the deleted spikes come back.
        await panel.locator("#blist tr[data-name] button").first.click()  # Preview restore
        await page.wait_for_timeout(300)
        preview_msg = await panel.locator("#bmsg").inner_text()
        preview = await page.evaluate(
            "(() => { const r = panel._s.restorePreview; return r && {lts: r.lts.length, states: r.states.length,"
            " legend: panel.$.legend.textContent}; })()"
        )
        await page.screenshot(path=str(OUT / "3a_restore_preview.png"), full_page=True)
        preview_ok = bool(preview) and preview["lts"] > 0 and preview["states"] > 0 and "obnoví se" in preview["legend"]
        print("restore preview in chart:", "OK" if preview_ok else "FAILED", "–", preview)
        await panel.locator("#blist tr[data-name] button.primary").click()  # Restore…
        await panel.locator("#blist tr[data-name] button.primary").click()  # Yes, restore
        await page.wait_for_timeout(500)
        restored_msg = await panel.locator("#bmsg").inner_text()
        await page.screenshot(path=str(OUT / "3b_restored.png"), full_page=True)
        cleared = await page.evaluate("panel._s.restorePreview === null")
        restore_ok = backup_ok and preview_ok and cleared and ("Obnoví se" in preview_msg) and ("Obnoveno" in restored_msg)
        print("backup + restore:", "OK" if restore_ok else "FAILED", "–", restored_msg.strip().replace("\n", " | "))

        # Swapped thresholds (below 50 > above 30) would match every value: the panel
        # must refuse before sending anything, for Preview and for Delete….
        # The restore preview scrolled the page: measure the chart again.
        await panel.locator("#canvas").scroll_into_view_if_needed()
        box = await panel.locator("#canvas").bounding_box()
        y = box["y"] + 150
        x1, x2 = box["x"] + box["width"] * 0.50, box["x"] + box["width"] * 0.66
        await page.mouse.move(x1, y)
        await page.mouse.down()
        await page.mouse.move(x2, y, steps=8)
        await page.mouse.up()
        runs_before = await page.evaluate("calls.filter(c => c.type === 'stats_cleaner/run').length")
        await panel.locator("#below").fill("50")
        await panel.locator("#actions button").first.click()  # Preview
        await page.wait_for_timeout(200)
        inverted_msg = await panel.locator("#msg").inner_text()
        await panel.locator("#actions button.danger").click()  # Delete…
        await page.wait_for_timeout(200)
        no_confirm = await panel.locator("#actions .confirmq").count() == 0
        await page.screenshot(path=str(OUT / "3c_inverted_thresholds.png"), full_page=True)
        runs_after = await page.evaluate("calls.filter(c => c.type === 'stats_cleaner/run').length")
        inverted_ok = runs_after == runs_before and no_confirm and (
            "Delete values below" in inverted_msg or "Smazat hodnoty pod" in inverted_msg
        )
        print("swapped thresholds:", "refused" if inverted_ok else "NOT refused", "–", inverted_msg.strip())
        await panel.locator("#below").fill("")

        await entity.fill("sensor.energy")
        await entity.press("Enter")
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(OUT / "4_sum_sensor.png"), full_page=True)

        calls = await page.evaluate("calls.map(c => c.type + (c.dry_run === undefined ? '' : ' dry_run=' + c.dry_run))")
        await browser.close()

    print("websocket calls:", *calls, sep="\n  ")
    ok = not errors and inverted_ok and restore_ok and "stats_cleaner/restore dry_run=true" in calls
    ok = ok and "stats_cleaner/backup_data" in calls and "stats_cleaner/restore dry_run=false" in calls and "stats_cleaner/run dry_run=true" in calls and "stats_cleaner/run dry_run=false" in calls
    if errors:
        print("JS errors:", errors)
    print("OK" if ok else "FAILED", "– screenshots in", OUT)
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", help="path to a Chrome/Chromium binary (default: Playwright's Chromium)")
    sys.exit(asyncio.run(main(ap.parse_args().chrome)))
