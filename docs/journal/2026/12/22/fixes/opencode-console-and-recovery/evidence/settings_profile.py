"""Profile the live Work settings read on a copy of a real ledger (local only).

Usage: python -I settings_profile.py <code root> <workspace state dir>
Copies only work-parallel* files (no config, no credentials) into a temp dir.
"""
import cProfile
import io
import os
import pstats
import shutil
import sys
import tempfile
import time
from pathlib import Path

for key in list(os.environ):
    if key.startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_")):
        del os.environ[key]
temp = Path(tempfile.mkdtemp(prefix="ciel-settings-"))
os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = str(temp)
os.environ["CLAUDE_CONFIG_DIR"] = str(temp / "claude")
root, source = sys.argv[1], Path(sys.argv[2])
for entry in source.glob("work-parallel*"):
    if entry.is_file() and not entry.name.endswith((".lock", ".tmp", "host.token")):
        shutil.copy2(entry, temp / entry.name)
sys.path.insert(0, root)
import ciel_runtime  # noqa: E402,F401
from ciel_runtime_support.work_live_settings import settings  # noqa: E402
from ciel_runtime_support.work_parallel_mcp import ledger  # noqa: E402

config = {"language": "ko", "current_provider": "cielairouter",
          "providers": {"cielairouter": {"current_model": "_bench", "base_url": "http://127.0.0.1:9"}}}
document = ledger().read()
print("leases", len(document.get("leases", {})))
for attempt in (1, 2):
    started = time.perf_counter()
    settings(config, {}, None)
    print("settings_seconds", attempt, round(time.perf_counter() - started, 2))
profile = cProfile.Profile()
profile.enable()
settings(config, {}, None)
profile.disable()
out = io.StringIO()
pstats.Stats(profile, stream=out).sort_stats("cumulative").print_stats(22)
print(out.getvalue()[-4200:])
