"""Screenshot the live (held) E2E session's web Work console: node n3's Fork starts panel.
usage: python fork-start-trace-web-shot.py <evidence dir>"""
import json
import sys
import urllib.parse
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1])
hold = json.loads((OUT / "hold.json").read_text(encoding="utf-8"))
url = f"http://127.0.0.1:{hold['router_port']}/ca/work/ui?session_id=" + urllib.parse.quote(hold["session_id"])
facts = {}
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    for name, width in (("web-desktop", 1280), ("web-phone", 390)):
        page = browser.new_page(viewport={"width": width, "height": 1300})
        page.goto(url)
        row = page.locator(".tree-row[data-id='n3']")
        row.first.wait_for(timeout=20000)
        row.first.click()
        box = page.locator(".node-fork-starts")
        box.first.wait_for(timeout=15000)
        box.first.scroll_into_view_if_needed()
        facts[name] = box.first.inner_text()
        page.screenshot(path=str(OUT / f"{name}-fork-starts.png"), full_page=False)
        page.close()
    browser.close()
(OUT / "web-fork-starts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(facts, ensure_ascii=False))
