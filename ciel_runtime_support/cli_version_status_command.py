"""AGY statusLine command: print the installed Ciel Runtime version.

usage: python cli_version_status_command.py agy [--then <base64 user command>]

AGY runs the command at most every 300 ms and stops one that takes longer than
5 s (antigravity.google docs/cli/statusline). A user's own statusLine command,
when there is one, runs first with the same stdin and its output is kept.
"""
from __future__ import annotations

import base64
import re
import subprocess
import sys
from pathlib import Path


def version_line() -> str:
    # The publisher stamps VERSION with the full channel version. Read from
    # this command's package, never from the CLI's stdin or another install.
    try:
        text = Path(__file__).with_name("runtime_constants.py").read_text(encoding="utf-8")
        match = re.search(r'^VERSION = "([0-9A-Za-z][0-9A-Za-z.+_-]{0,79})"$', text, re.M)
    except OSError:
        return ""
    return f"ciel-runtime {match.group(1)}" if match else ""


def main(argv: list[str]) -> int:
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
    line = version_line()
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
