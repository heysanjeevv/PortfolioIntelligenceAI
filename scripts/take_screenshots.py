"""Capture the README / tutorial screenshots from a running dashboard.

    .venv/bin/python -m pia.cli serve            # in one terminal
    .venv/bin/python scripts/take_screenshots.py  # in another

Uses your installed Google Chrome through Playwright (pip install playwright; no browser download needed).
Only the fictional demo portfolio and example plan inputs are used, so no personal data appears in the images.
Writes PNGs (1440x900 at 2x) to docs/screenshots/.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
SYMBOL = sys.argv[2] if len(sys.argv) > 2 else "INFY"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    done, failed = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="dark")
        page.set_default_timeout(60_000)

        def element(loc, path) -> None:
            """Screenshot one card without the sticky top bar painted over it."""
            page.add_style_tag(content=".topbar{position:static!important}")
            loc.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            loc.screenshot(path=path)

        def shot(name: str, fn) -> None:
            try:
                fn()
                done.append(name)
            except Exception as exc:  # noqa: BLE001 - keep going, report at the end
                failed.append(f"{name}: {exc}")

        def go(mode: str) -> None:
            page.goto(f"{URL}/?shot={mode}#{mode}")      # a full load each time: clean styles and scroll
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1200)

        def drawer_to(text: str) -> None:
            page.evaluate("""(t) => { const b = document.querySelector('.drawer-b');
                const h = [...b.querySelectorAll('h3')].find(x => x.textContent.trim().startsWith(t));
                if (h) { h.scrollIntoView({block: 'start'}); b.scrollTop -= 16; } }""", text)
            page.wait_for_timeout(500)

        # 1. Markets
        shot("01-markets", lambda: (go("markets"), page.wait_for_selector("text=Top movers"),
                                    page.screenshot(path=OUT / "01-markets.png")))

        # 2-4. Portfolio Doctor with the fictional demo portfolio
        def doctor():
            go("doctor")
            page.click("#btn-sample")
            page.wait_for_selector("#btn-analyze", state="visible")
            page.wait_for_timeout(1500)
            page.screenshot(path=OUT / "02-doctor-confirm.png")
            if page.is_visible("#btn-confirm-all"):
                page.click("#btn-confirm-all")
                page.wait_for_timeout(800)
            page.click("#btn-analyze")
            page.wait_for_selector("#d-results .card", state="visible", timeout=180_000)
            page.wait_for_timeout(2500)
            page.evaluate("document.querySelector('#d-results').scrollIntoView({block: 'start'}); window.scrollBy(0, -90)")
            page.wait_for_timeout(600)
            page.screenshot(path=OUT / "03-doctor-report.png")
            acts = page.locator("#d-results .card", has_text="Proposals for every holding").first
            acts.evaluate("e => { e.scrollIntoView({block: 'start'}); window.scrollBy(0, -72); }")
            page.wait_for_timeout(500)
            page.screenshot(path=OUT / "03b-doctor-actions.png")
            element(page.locator("#d-results .card", has_text="Last year, replayed").first, OUT / "04-doctor-backtest.png")
        shot("02-04-doctor", doctor)

        # 5-6. Build a portfolio with example inputs
        def build():
            go("build")
            for sel, v in (("#b-initial", "500000"), ("#b-monthly", "20000")):
                page.fill(sel, v)
            fields = page.locator("#build input[placeholder='10'], #build input[placeholder='12'], #build input[placeholder='35'], "
                                  "#build input[placeholder='1,00,000'], #build input[placeholder='60,000']")
            for i, v in enumerate(("10", "12", "32", "120000", "60000")):
                fields.nth(i).fill(v)
            page.click("#btn-build")
            page.wait_for_selector("text=Direct stocks", timeout=120_000)
            page.wait_for_timeout(2500)
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=OUT / "05-build-plan.png")
            element(page.locator("#sec-stocks"), OUT / "06-build-stocks.png")
            element(page.locator("#b-results .card", has_text="Last year, replayed").first, OUT / "07-build-backtest.png")
        shot("05-07-build", build)

        # 8-13. Stocks page, pick journal and one company in depth
        def stocks():
            go("stocks")
            page.wait_for_selector("#st-table table")
            page.wait_for_timeout(1500)
            page.screenshot(path=OUT / "08-stocks.png")
            element(page.locator("#st-journal"), OUT / "09-pick-journal.png")
            page.evaluate("window.scrollTo(0, 0)")
            page.evaluate(f"stockDrawer('{SYMBOL}')")
            page.wait_for_selector(".drawer h2")
            page.wait_for_timeout(1500)
            page.screenshot(path=OUT / "10-stock-overview.png")
            for name, head in (("11-stock-forensic", "Deeper checks"), ("12-stock-valuation", "Valuation"),
                               ("13-stock-kill-criteria", "Against its sector")):
                drawer_to(head)
                page.screenshot(path=OUT / f"{name}.png")
        shot("08-13-stocks", stocks)

        # 17-20. The plain-language research report for the same company
        def report():
            page.goto(f"{URL}/?shot=report#report/{SYMBOL}")
            page.wait_for_selector(".rp h1")
            page.wait_for_timeout(1500)
            page.screenshot(path=OUT / "17-report-summary.png")
            for name, head in (("18-report-scorecard", "The scorecard"), ("18b-report-price", "How the share price has done"),
                               ("19-report-money", "How the business makes money"),
                               ("20-report-fair-price", "Is the price fair?")):
                page.evaluate("""(t) => { const h = [...document.querySelectorAll('.rp-body h2')]
                    .find(x => x.textContent.trim().startsWith(t));
                    if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, -84); } }""", head)
                page.wait_for_timeout(600)
                page.screenshot(path=OUT / f"{name}.png")
        shot("17-20-report", report)

        # 14-16. AI team, AI research, data sources
        shot("14-monitor", lambda: (go("monitor"), page.wait_for_selector("#mon-agents .card, #mon-agents > *"),
                                    page.wait_for_timeout(1500), page.screenshot(path=OUT / "14-monitor.png")))
        shot("15-ai-research", lambda: (go("research"), page.wait_for_timeout(1500),
                                        page.screenshot(path=OUT / "15-ai-research.png")))
        shot("16-data", lambda: (go("data"), page.wait_for_timeout(2000), page.screenshot(path=OUT / "16-data.png")))
        browser.close()
    print("saved:", ", ".join(done))
    if failed:
        print("failed:\n  " + "\n  ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
