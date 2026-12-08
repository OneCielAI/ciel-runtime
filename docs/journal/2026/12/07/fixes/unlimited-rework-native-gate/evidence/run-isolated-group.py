"""Run only explicit repository test files, with inherited runtime pointers removed."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
if len(sys.argv) < 3:
    raise SystemExit('usage: run-isolated-group.py GROUP FILE [FILE ...]')
root = Path(__file__).resolve().parents[1]
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
    ('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_TEST_ISOLATED='1', PYTHONIOENCODING='utf-8')
files = sys.argv[2:]
if any(Path(f).name != f or not (root / 'tests' / f).is_file() for f in files):
    raise SystemExit('every test filename must exist directly under tests/')
# Match the group runner selection first; never silently omit an explicit file.
spec = importlib.util.spec_from_file_location('isolated_runner_policy', root / 'scripts/run_test_group.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
wrong = {f: runner.group_for(f) for f in files if runner.group_for(f) != sys.argv[1]}
if wrong:
    raise SystemExit('wrong group: ' + str(wrong))
args = [sys.executable, str(root / 'scripts/run_test_group.py'), sys.argv[1]]
for f in files:
    args.extend(['--only', f])
raise SystemExit(subprocess.run(args, cwd=root, env=env).returncode)
