"""Regenerate the README screenshots in docs/images/ from the running app and the sample data.

    python scripts/screenshots.py            uses LLM_PROVIDER from .env (Claude, if AWS is set up)
    python scripts/screenshots.py --offline  no model: the offline writer reuses the closest approved answer

Needs `pip install -r requirements-dev.txt` and Microsoft Edge or Google Chrome.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
SAMPLE = ROOT / "data" / "samples" / "Example Capital - Vendor Due Diligence Questionnaire.docx"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.offline:
        os.environ["LLM_PROVIDER"] = "offline"
    sys.path.insert(0, str(ROOT))
    import app
    from ddq_rag.config import settings
    from ddq_rag.usage import UsageLog
    from playwright.sync_api import sync_playwright

    port = free_port()
    demo = app.create_app(app.build_engine(), UsageLog(settings.usage_db))
    demo.queue().launch(server_name="127.0.0.1", server_port=port, prevent_thread_lock=True, quiet=True,
                        allowed_paths=[str(settings.exports_dir), str(settings.policies_dir)])
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = None
            for channel in ("msedge", "chrome", None):
                try:
                    browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
                    break
                except Exception:
                    continue
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme="dark")
            page.goto(f"http://127.0.0.1:{port}/?__theme=dark")
            page.wait_for_selector("#chat .intro h1", timeout=60_000)      # the app opens on Chat
            page.wait_for_timeout(1200)
            page.screenshot(path=str(OUT / "chat-start.png"))
            page.fill(".composer textarea", "Is client data encrypted at rest and in transit?")
            page.click(".composer button")
            page.wait_for_selector(".sources .ev", timeout=120_000)
            page.wait_for_timeout(1500)
            page.screenshot(path=str(OUT / "chat-answer.png"))

            page.click("button.tab:has-text('Document Scanner')")
            page.wait_for_selector("#scan .intro h1", timeout=30_000)
            page.wait_for_timeout(800)
            page.screenshot(path=str(OUT / "scanner-start.png"))

            page.set_input_files(".drop input[type=file]", str(SAMPLE))
            page.wait_for_timeout(1500)
            page.click(".go")
            page.wait_for_selector(".cards .card", timeout=300_000)
            page.wait_for_timeout(1500)
            page.screenshot(path=str(OUT / "scanner-results.png"))
            page.locator(".card details summary").first.click()
            page.wait_for_timeout(600)
            page.screenshot(path=str(OUT / "scanner-evidence.png"))
            page.locator(".card details summary").first.click()        # close it again
            page.click(".segmented label:has-text('All answers')")
            page.wait_for_timeout(1000)
            page.screenshot(path=str(OUT / "scanner-all-answers.png"))
            browser.close()
    finally:
        demo.close()
    print("Saved to", OUT)


if __name__ == "__main__":
    main()
