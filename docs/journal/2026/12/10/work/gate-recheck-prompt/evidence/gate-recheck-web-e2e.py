"""Real router (ciel_runtime.py serve), isolated profile: the web Work console lists the new
gate_idle_recheck prompt, an operator edits and saves it in the Workflow tab, REST shows the
edit, and Reset restores the default. Screenshots before, after save, after reset.
usage: python gate-recheck-web-e2e.py <tree> <evidence dir>"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="gate-recheck-web-"))
home, cfg, folder = root / "home", root / "cfg", root / "workspace"
for d in (home, cfg, folder, home / "AppData" / "Roaming", home / "AppData" / "Local"):
    d.mkdir(parents=True, exist_ok=True)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
SID = "claude:gate-recheck-e2e"
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "OPENAI_", "CODEX_"))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port),
           CLAUDE_CONFIG_DIR=str(home / ".claude"), HOME=str(home), USERPROFILE=str(home),
           APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
           TEMP=str(root), TMP=str(root))
(cfg / "config.json").write_text(json.dumps({"current_provider": "cielairouter", "work_mode": True, "providers": {
    "cielairouter": {"base_url": "http://127.0.0.1:9", "api_key": "fixture-not-real", "current_model": "stub-model"}}}),
    encoding="utf-8")
BASE = f"http://127.0.0.1:{port}"
Q = "?session_id=" + urllib.parse.quote(SID)


def bind_session():
    """The router's instance knows this conversation the way a live CLI records it."""
    end = time.time() + 30
    while time.time() < end:
        instances = [p for p in (cfg / "router-instances").glob("*") if p.is_dir()]
        if instances:
            for instance in instances:
                (instance / "compaction-scope.json").write_text(json.dumps(
                    {"runtime": "claude", "session_id": SID.split(":")[1]}), encoding="utf-8")
            return [p.name for p in instances]
        time.sleep(0.5)
    raise RuntimeError("router instance directory never appeared")


def rest_prompt():
    with urllib.request.urlopen(BASE + "/ca/work/api/v1/workflow/prompts" + Q, timeout=10) as r:
        rows = json.load(r)["prompts"]
    return next(row for row in rows if row["name"] == "gate_idle_recheck")


facts = {}
proc = subprocess.Popen([sys.executable, str(tree / "ciel_runtime.py"), "serve"], env=env, cwd=str(folder),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    end = time.time() + 90
    while time.time() < end:
        try:
            urllib.request.urlopen(BASE + "/health", timeout=3)
            break
        except Exception:
            time.sleep(0.5)
    facts["instances"] = bind_session()
    before = rest_prompt()
    facts["rest_before"] = {"using_default": before["using_default"], "starts": before["value"][:40]}
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True,
                                    executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(BASE + "/ca/work/ui" + Q)
        page.get_by_role("tab", name="Workflow").click()
        box = page.get_by_label("Prompt gate_idle_recheck")
        box.wait_for(timeout=20000)
        item = box.locator("xpath=ancestor::div[contains(@class,'item')][1]")
        item.scroll_into_view_if_needed()
        item.screenshot(path=str(out / "web-01-default.png"))
        page.screenshot(path=str(out / "web-01-default-page.png"))
        box.fill("E2E EDITED: 체커가 없다고 하면 메인이 두 번 확인")
        item.get_by_role("button", name="Apply").click()
        page.wait_for_timeout(2000)
        after = rest_prompt()
        facts["rest_after_apply"] = {"using_default": after["using_default"], "value": after["value"]}
        box = page.get_by_label("Prompt gate_idle_recheck")
        box.wait_for(timeout=20000)
        item = box.locator("xpath=ancestor::div[contains(@class,'item')][1]")
        item.scroll_into_view_if_needed()
        item.screenshot(path=str(out / "web-02-edited.png"))
        page.screenshot(path=str(out / "web-02-edited-page.png"))
        item.get_by_role("button", name="Reset to default").click()
        # The console's own confirmation (an in-page dialog, not window.confirm).
        page.get_by_role("button", name="Confirm").click()
        page.wait_for_timeout(2000)
        reset = rest_prompt()
        facts["rest_after_reset"] = {"using_default": reset["using_default"], "equals_default": reset["value"] == reset["default"]}
        box = page.get_by_label("Prompt gate_idle_recheck")
        box.wait_for(timeout=20000)
        item = box.locator("xpath=ancestor::div[contains(@class,'item')][1]")
        item.scroll_into_view_if_needed()
        item.screenshot(path=str(out / "web-03-reset.png"))
        page.screenshot(path=str(out / "web-03-reset-page.png"))
        browser.close()
finally:
    proc.terminate()
    try:
        proc.wait(10)
    except Exception:
        proc.kill()
facts["ok"] = (facts["rest_before"]["using_default"] is True
               and facts["rest_after_apply"]["using_default"] is False
               and facts["rest_after_apply"]["value"].startswith("E2E EDITED")
               and facts["rest_after_reset"]["using_default"] is True
               and facts["rest_after_reset"]["equals_default"] is True)
(out / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(facts, ensure_ascii=False))
