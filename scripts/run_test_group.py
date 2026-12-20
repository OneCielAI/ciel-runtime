#!/usr/bin/env python3
"""Run deterministic, non-overlapping unittest groups for parallel CI."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = ROOT / "tests"
GROUPS = ("unit", "router", "channel", "runtime")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def group_for(filename: str) -> str:
    stem = filename.removeprefix("test_").removesuffix(".py")
    if "channel" in stem or stem in {"cron_tools"}:
        return "channel"
    if stem.startswith(("codex", "agy", "advisor")) or stem in {
        "headless_update_checks",
        "install_diagnostics",
        "menu_key_debug",
        "review_command_passthrough",
        "statusline",
        "version_sync",
        "web_chat_ui",
    }:
        return "runtime"
    if any(
        marker in stem
        for marker in (
            "provider",
            "router",
            "upstream",
            "api_key",
            "rate_limit",
            "anthropic",
            "claude_native",
            "deepseek",
            "fireworks",
            "kimi",
            "lm_studio",
            "ollama",
            "opencode",
            "openrouter",
            "vllm",
            "zai",
        )
    ):
        return "router"
    return "unit"


def files_for(group: str) -> list[Path]:
    return [path for path in sorted(TEST_DIR.glob("test_*.py")) if group_for(path.name) == group]


def isolate_runtime_state() -> tempfile.TemporaryDirectory[str]:
    """Keep test routers and state away from the user's live runtime.

    A run started inside a Ciel session inherits that session's CIEL_RUNTIME_*
    values (launch folder, direct-gateway flag, provider, host token). CI has
    none of them, so they are dropped here: 2026-12-19 an inherited
    CIEL_RUNTIME_DIRECT_GATEWAY_ACTIVE=0 failed two launch tests that pass on
    CI, and an inherited CIEL_RUNTIME_LAUNCH_CWD made Work status reads write
    the default SOW template into the live checkout. The launch folder points
    at a temporary workspace so workspace-root defaults stay in the test state.
    """

    state = tempfile.TemporaryDirectory(prefix="ciel-runtime-tests-")
    for key in [key for key in os.environ if key.startswith("CIEL_RUNTIME_")]:
        del os.environ[key]
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    finally:
        probe.close()
    workspace = Path(state.name) / "workspace"
    workspace.mkdir()
    os.environ["CIEL_RUNTIME_CONFIG_DIR"] = state.name
    os.environ["CIEL_RUNTIME_ROUTER_PORT"] = str(port)
    os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
    os.environ["CIEL_RUNTIME_LAUNCH_CWD"] = str(workspace)
    return state


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("group", choices=GROUPS)
    parser.add_argument("--shard", help="deterministic one-based shard I/N (for example 2/3)")
    parser.add_argument("--exclude", action="append", default=[], help="exclude an exact test filename")
    parser.add_argument("--only", action="append", default=[], help="run only these exact test filenames")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    files = [path for path in files_for(args.group) if path.name not in set(args.exclude)
             and (not args.only or path.name in set(args.only))]
    shard_label = ""
    if args.shard:
        try:
            part, total = (int(value) for value in args.shard.split("/", 1))
        except (ValueError, TypeError):
            parser.error("--shard must be I/N")
        if total < 1 or part < 1 or part > total:
            parser.error("--shard requires 1 <= I <= N")
        files = [path for index, path in enumerate(files) if index % total == part - 1]
        shard_label = f" shard {part}/{total}"
    if args.list:
        print("\n".join(path.name for path in files))
        return 0
    isolated_state = isolate_runtime_state()
    suite = unittest.TestSuite()
    loader = unittest.defaultTestLoader
    for path in files:
        suite.addTests(loader.discover(str(TEST_DIR), pattern=path.name))
    print(f"Running {args.group} test group{shard_label} ({len(files)} files)", flush=True)
    try:
        return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1
    finally:
        isolated_state.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
