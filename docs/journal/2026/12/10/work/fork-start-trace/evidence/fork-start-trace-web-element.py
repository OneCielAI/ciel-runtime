"""Re-serve the finished E2E's isolated config with a real router and screenshot node n3's Fork starts box.
usage: python fork-start-trace-web-element.py <tree> <e2e scratch root> <session id> <evidence dir>"""
import json, os, socket, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path
tree, scratch, sid, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
cfg, ws, tmp = scratch / 'tmp' / 'cfg', scratch / 'workspace', scratch / 'tmp'
with socket.socket() as s:
    s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(scratch / 'claude'), TEMP=str(tmp), TMP=str(tmp))
proc = subprocess.Popen([sys.executable, str(tree / 'ciel_runtime.py'), 'serve'], env=env, cwd=str(ws),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.time() + 90
    while time.time() < end:
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3); break
        except Exception:
            time.sleep(0.5)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        page = browser.new_page(viewport={"width": 1280, "height": 1300})
        page.goto(f'http://127.0.0.1:{port}/ca/work/ui?session_id=' + urllib.parse.quote(sid))
        page.locator(".tree-row[data-id='n3']").first.wait_for(timeout=20000)
        page.locator(".tree-row[data-id='n3']").first.click()
        box = page.locator(".node-fork-starts").first
        box.wait_for(timeout=15000)
        box.screenshot(path=str(out / 'web-fork-starts-box.png'))
        print(json.dumps({'box_text': box.inner_text()}, ensure_ascii=False))
        browser.close()
finally:
    proc.terminate()
    try: proc.wait(10)
    except Exception: proc.kill()
