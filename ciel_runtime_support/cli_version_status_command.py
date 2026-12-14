"""AGY statusLine command: print the CLI version AGY sends on stdin.

usage: python cli_version_status_command.py agy [--then <base64 user command>]

AGY runs the command at most every 300 ms and stops one that takes longer than
5 s (antigravity.google docs/cli/statusline). A user's own statusLine command,
when there is one, runs first with the same stdin and its output is kept.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys

_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,39}")


def version_line(label: str, payload: object) -> str:
    version = str(payload.get("version") or "").strip() if isinstance(payload, dict) else ""
    return f"{label} {version}" if _VERSION.fullmatch(version) else ""


def main(argv: list[str]) -> int:
    label = argv[1] if len(argv) > 1 and re.fullmatch(r"[a-z]{1,16}", argv[1]) else "cli"
    raw = sys.stdin.buffer.read()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(argv) > 3 and argv[2] == "--then":
        try:
            command = base64.b64decode(argv[3], validate=True).decode("utf-8")
            result = subprocess.run(command, shell=True, input=raw, capture_output=True, timeout=4)
            own = result.stdout.decode("utf-8", "replace").rstrip("\r\n")
            if own:
                print(own)
        except Exception:
            pass
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeError, ValueError):
        payload = {}
    line = version_line(label, payload)
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
