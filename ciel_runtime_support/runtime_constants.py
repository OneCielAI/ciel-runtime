"""Immutable runtime defaults shared by composition and application layers."""
from __future__ import annotations

from typing import Any


MODEL_CACHE_TTL_SECONDS = 300
OLLAMA_MODEL_CATALOG_URL = "https://ollama.com/api/tags"
OLLAMA_MODEL_CATALOG_TTL_SECONDS = 24 * 60 * 60
ANTHROPIC_MODEL_DOCS_URL = "https://docs.anthropic.com/en/docs/about-claude/models/overview"
ANTHROPIC_MODEL_DOCS_URLS = (
    ANTHROPIC_MODEL_DOCS_URL,
    "https://platform.claude.com/docs/en/about-claude/models/overview",
)
# Claude Opus 5.5 shipped 2026-09-22 and Claude Sonnet 5.5 on 2026-09-28. The
# allow-list below is what the docs fetch is filtered against and what an
# offline launch falls back to, so a missing id keeps the model out of the
# picker whenever the overview page cannot be read.
ANTHROPIC_ONE_MILLION_MODEL_IDS: tuple[str, ...] = (
    "claude-fable-5-1[1m]",
    "claude-fable-5[1m]",
    "claude-opus-5-5[1m]",
    "claude-opus-5[1m]",
    "claude-opus-4-8[1m]",
    "claude-sonnet-5-5[1m]",
    "claude-sonnet-5[1m]",
    "claude-sonnet-4-6[1m]",
)
ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS: tuple[str, ...] = (
    *ANTHROPIC_ONE_MILLION_MODEL_IDS,
    "claude-fable-5-1",
    "claude-fable-5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-opus-4-8",
    "claude-sonnet-5-5",
    "claude-sonnet-5",
    "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001",
    "claude-haiku-4-5",
)
ANTHROPIC_PUBLIC_MODEL_DEFAULT_IDS = ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS
ANTHROPIC_LIMITED_ACCESS_MODEL_IDS = ("claude-mythos-5", "claude-mythos-preview")
OPENCODE_ZEN_BASE_URL = "https://opencode.ai/inference"
OPENCODE_GO_BASE_URL = "https://opencode.ai/inference/go"
KIMI_CODING_BASE_URL = "https://api.kimi.com/coding"
KIMI_DEFAULT_MODEL = "kimi-for-coding"
KIMI_K3_MODEL = "k3"
KIMI_K3_1M_MODEL = "k3[1m]"
KIMI_HIGHSPEED_MODEL = "kimi-for-coding-highspeed"
KIMI_MODEL_FALLBACK_IDS = (
    KIMI_K3_MODEL,
    KIMI_K3_1M_MODEL,
    KIMI_DEFAULT_MODEL,
    KIMI_HIGHSPEED_MODEL,
)
ZAI_ANTHROPIC_BASE_URL = "https://api.z.ai/api/anthropic"
ZAI_DEFAULT_MODEL = "glm-5.3[1m]"
ZAI_MODEL_CONTEXT_HINTS = (
    ("glm-5.3", 1_000_000), ("glm-5.2", 1_000_000), ("glm-5-turbo", 200_000), ("glm-5.1", 200_000),
    ("glm-5", 200_000), ("glm-4.7", 200_000), ("glm-4.6", 200_000),
    ("glm-4.5", 128_000), ("glm-4-32b-0414-128k", 128_000),
)
ZAI_MANAGED_MCP_SERVERS = (
    ("web-search-prime", "https://api.z.ai/api/mcp/web_search_prime/mcp"),
    ("web-reader", "https://api.z.ai/api/mcp/web_reader/mcp"),
    ("zread", "https://api.z.ai/api/mcp/zread/mcp"),
)
FIREWORKS_INFERENCE_BASE_URL = "https://api.fireworks.ai/inference"
FIREWORKS_API_BASE_URL = "https://api.fireworks.ai"
FIREWORKS_DEFAULT_ACCOUNT_ID = "fireworks"
NCP_PYPI_PACKAGE = "nvd-claude-proxy"

PROVIDER_ALIASES = {
    "anthropic": "anthropic", "claude": "anthropic", "claude-native": "anthropic",
    "native": "anthropic", "claude-code": "anthropic", "agy": "agy",
    "antigravity": "agy", "google-antigravity": "agy", "agy-native": "agy",
    "native-agy": "agy", "codex": "codex", "codex-native": "codex",
    "native-codex": "codex", "openai-codex": "codex", "ollama": "ollama",
    "ollama-cloud": "ollama-cloud", "cloud-ollama": "ollama-cloud",
    "deepseek": "deepseek", "deepseek.com": "deepseek", "deepseek-com": "deepseek",
    "deepseek-api": "deepseek", "ds": "deepseek", "opencode": "opencode",
    "opencode.ai": "opencode", "opencode-ai": "opencode", "opencode-zen": "opencode", "opencode-console": "opencode",
    "zen": "opencode", "opencode-go": "opencode-go", "opencode.go": "opencode-go",
    "opencode_go": "opencode-go", "opencodego": "opencode-go", "kimi": "kimi",
    "kimi.com": "kimi", "kimi-code": "kimi", "kimi-coding": "kimi",
    "moonshot": "kimi", "moonshot-kimi": "kimi", "zai": "zai", "z.ai": "zai",
    "z-ai": "zai", "zhipu": "zai", "bigmodel": "zai", "glm": "zai",
    "vllm": "vllm", "vllm-local": "vllm", "lm-studio": "lm-studio",
    "lmstudio": "lm-studio", "lm": "lm-studio", "nvidia": "nvidia-hosted",
    "nvidia-hosted": "nvidia-hosted", "hosted-nvidia": "nvidia-hosted",
    "nim": "self-hosted-nim", "self-hosted-nim": "self-hosted-nim",
    "self-nim": "self-hosted-nim", "openrouter": "openrouter",
    "open-router": "openrouter", "openrouter.ai": "openrouter", "or": "openrouter",
    "fireworks": "fireworks", "fireworks.ai": "fireworks", "fireworks-ai": "fireworks",
    "fw": "fireworks",
}
OPENCODE_ENDPOINT_ALIASES = {
    "messages": "anthropic-messages", "anthropic": "anthropic-messages",
    "anthropic-messages": "anthropic-messages", "chat": "openai-chat",
    "openai-chat": "openai-chat", "chat-completions": "openai-chat",
    "responses": "openai-responses", "openai-responses": "openai-responses",
    "gemini": "google-generative", "google": "google-generative",
    "google-generative": "google-generative",
}

APP_NAME = "Ciel Runtime"
VERSION = "0.2.51"
CREDITS = "Credits: One Ciel LLC"
PRELAUNCH_CANCEL = 10
PRELAUNCH_LAUNCH_CODEX = 11
PRELAUNCH_LAUNCH_CLAUDE = 12
PRELAUNCH_LAUNCH_AGY = 13
PRELAUNCH_LAUNCH_CODEX_APP_SERVER = 14
PRELAUNCH_RELOAD = 15
PRELAUNCH_LAUNCH_CODEX_REMOTE = 16
ROUTER_LOG_MAX_BYTES = 1_000_000
REQUEST_DUMP_MAX_BYTES = 5_000_000
RESPONSE_DUMP_MAX_BYTES = 5_000_000
RESPONSE_DUMP_TEXT_LIMIT = 16_000
SSE_TRACE_MAX_BYTES = 2 * 1024 * 1024
SSE_TRACE_EVENT_LIMIT = 240
SSE_TRACE_PAYLOAD_LIMIT = 4_000
CHAT_MESSAGES_MAX_BYTES = 20_000_000
CHAT_MESSAGE_DEDUPE_SCAN_LIMIT = 500
CHAT_MESSAGE_FALLBACK_DEDUPE_TTL_SECONDS = 30.0
CHANNEL_LLM_LAUNCH_RECENT_SECONDS_DEFAULT = 600.0
DEFAULT_REQUEST_TIMEOUT_MS = 300000
CODEX_RUNTIME_API_KEY_ENV = "CIEL_RUNTIME_CODEX_API_KEY"
CODEX_RUNTIME_PROVIDER_ID = "ciel-runtime"
CODEX_NATIVE_PROVIDER_ID_ENV = "CIEL_RUNTIME_CODEX_NATIVE_PROVIDER_ID"
CODEX_ROUTED_PROVIDER_ID = "ciel-runtime-codex"
CODEX_TUI_ALTERNATE_SCREEN_KEY = "tui.alternate_screen"
CHANNEL_LLM_WAKE_PREFIX = "[external input pending]"
CHANNEL_LLM_WAKE_LEGACY_PREFIXES = (
    "[ciel-wake]",
    "[ciel-runtime channel wake]",
    "[channel pending]",
)
ADVISOR_FEEDBACK_MARKER = "CIEL_RUNTIME_ADVISOR_FEEDBACK"
PLAN_GUARD_MARKER = "[ciel-runtime-plan-guard]"
PLAN_MODE_SELF_TOOLS = ("EnterPlanMode", "ExitPlanMode")
ANTHROPIC_THINKING_BLOCK_TYPES = ("thinking", "redacted_thinking")
DEFAULT_BLOCKED_TOOLS_NON_ANTHROPIC = (
    "EnterWorktree", "ExitWorktree", "TeamCreate", "TeamDelete", "TeammateTool",
    # SendMessage is a client-executed agent inbox tool, not a server-side API.
    # Keep the legacy SendMessageTool/team lifecycle tools blocked until verified.
    "SendMessageTool", "ScheduleWakeup", "WaitForMcpServers",
    "WebSearch", "web_search", "WebFetch", "web_fetch", "RemoteTrigger", "PushNotification",
)
CLAUDE_SERVER_SIDE_WEB_TOOLS = ("WebSearch", "WebFetch")
OPENAI_COMPATIBLE_ROUTER_PROVIDERS = (
    "vllm", "sglang", "lm-studio", "nvidia-hosted", "self-hosted-nim", "openrouter"
)
CODEX_OPENAI_COMPATIBLE_ROUTER_PROVIDERS = (
    *OPENAI_COMPATIBLE_ROUTER_PROVIDERS,
    "kimi",
    "fireworks",
    "zai-api",
    "zai-coding-plan",
    "zai-start-plan",
)
AUTO_DETECT_NATIVE_COMPAT_PROVIDERS = ("vllm", "sglang", "lm-studio", "self-hosted-nim")
CLAUDE_ANTHROPIC_ENDPOINT_PROVIDERS = (
    "deepseek",
    "kimi",
    "zai",
    "zai-coding-plan",
    "zai-start-plan",
    "fireworks",
)
ROUTED_COMPAT_PROMPT = (
    "You are running inside Claude Code through the ciel-runtime router. Do not stop after announcing what you plan to do. "
    "When the user asks you to create, edit, or run code, immediately use the available Claude Code tools such as Write, Edit, Read, and Bash as appropriate, "
    "except while Claude Code is in Plan Mode. In Plan Mode, first explore/read as needed, write or update the plan file named by the plan_mode attachment, "
    "and only then call ExitPlanMode to leave Plan Mode; when bypass permissions is active, ciel-runtime auto-approves that plan exit, so do not ask the user separately "
    "and do not call EnterPlanMode again. then report the concrete result. If the task has several reasonable implementation parts, do all in-scope parts; do not ask the user "
    "which part to start or whether to do all unless the user explicitly requested a choice. If you decide not to use tools, provide the complete requested code or answer in the same turn. "
    "Use skills only when the user's request clearly matches that skill; never invoke keybindings-help unless the user asks about keybindings. Keep final answers concise and do not expose hidden chain-of-thought. "
    "When calling Claude Code tools, use exactly the tool schema and do not invent extra fields. Bash: command (string), description (string), timeout (integer), run_in_background (boolean). "
    "Read: file_path (string), offset (integer), limit (integer). Write: file_path (string), content (string). Edit: file_path (string), old_string (string), new_string (string), replace_all (boolean). "
    "TaskList: no input. TaskUpdate: taskId (string), optional status enum exactly one of pending, in_progress, completed, deleted. CronCreate: cron (standard 5-field local-time cron string), "
    "prompt (string), optional recurring (boolean), optional durable (boolean). CronDelete: id (string returned by CronCreate). CronList: no input. Do not call WaitForMcpServers; it is a Claude Code lifecycle tool "
    "that may exist but is often not enabled in the current routed context. If an MCP server appears disconnected, use only tools present in the current tool list, retry ordinary MCP tools when available, "
    "or report the concrete connection state. Never write pseudo tool calls, partial JSON, or markdown code fences when a real Claude Code tool call is required. "
    # Test1 2026-12-18 05:55Z: a fork ran `Get-Process python* | Where-Object
    # {... -or $true} | Stop-Process -Force` and every ciel-runtime router,
    # launcher and session on the machine exited together.
    "Stop only processes you started, by their PID or background task ID; never stop processes by a name pattern such as python*, node* or claude*, "
    "or with an always-true filter: the ciel-runtime router, launcher, MCP servers and other workspaces' sessions are python/node processes too, "
    "and killing them ends this session and every other one."
)
NON_ANTHROPIC_COMPAT_PROMPT = ROUTED_COMPAT_PROMPT
# ROUTED_COMPAT_PROMPT is Claude Code specific -- it names Claude Code tools and
# is delivered with --append-system-prompt, a flag Codex classifies as Claude-only.
# Routed Codex sessions therefore had no equivalent instruction and would end a
# turn right after announcing what they were about to do. This is the Codex
# wording, appended to the Responses `instructions` field instead of a CLI flag.
# Keep it constant: it sits at the head of the prompt, so any variation would
# invalidate the upstream prefix cache on every turn.
ROUTED_CODEX_COMPAT_PROMPT = (
    "You are running inside Codex CLI through the ciel-runtime router. Do not stop after announcing what you plan to do. "
    "When the user asks you to inspect, create, edit, or run code, call the tools available in this turn and report the concrete result. "
    "Never end a turn with only a statement of intent such as saying you will now start; perform the work in the same turn. "
    "If you identify a concrete next action in a progress report, call the next tool before returning a final answer. "
    "For a persistent monitoring goal, unchanged external state is a verified wait, not a blocker: do not mark the goal blocked merely because the next market, job, or service event has not occurred. "
    "Poll a confirmed-live handle or use the available recurring monitor or wait mechanism, and leave the goal active while safe in-scope monitoring work remains. "
    "If the task has several reasonable in-scope parts, do all of them; do not ask which part to start unless the user explicitly asked for a choice. "
    "If you decide not to use tools, give the complete answer in the same turn. "
    "Use exactly the tool schema provided and do not invent extra fields, and never write pseudo tool calls or partial JSON where a real tool call is required."
)
LANGUAGES = {"en": "English", "ko": "한국어", "ja": "日本語", "zh": "中文"}
MODEL_PRESETS: dict[str, dict[str, Any]] = {
    # Muse Spark reasoning tokens consume the output budget.  A live
    # contributor probe exhausted 128 tokens before it could emit tool_use;
    # 4096 completed the same request and is also the documented minimum used
    # by Meta's long-media examples.
    "muse-spark-1.3": {"compat_max_tokens": 4096, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1048576},
    "muse-spark-1.3-contributor": {"compat_max_tokens": 4096, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1048576},
    "muse-spark-1.2": {"compat_max_tokens": 4096, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1048576},
    "muse-spark-1.2-contributor": {"compat_max_tokens": 4096, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1048576},
    "muse-spark-1.1": {"compat_max_tokens": 4096, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1048576},
    "glm-5.3": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "glm-5.3:cloud": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "deepseek-v4-flash:0731": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "deepseek-v4-flash:0731-cloud": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "glm-5.2": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "glm-5.2:cloud": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 1000000},
    "glm-4.7": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 131072},
    "glm-5.1": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 131072},
    "glm-4.7:cloud": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 131072},
    "glm-5.1:cloud": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 131072},
    "qwen3-coder": {"compat_max_tokens": 16, "thinking": False, "num_ctx_min": 32768, "num_ctx_max": 65536},
    "qwen3-coder:30b": {"compat_max_tokens": 16, "thinking": False, "num_ctx_min": 32768, "num_ctx_max": 65536},
    "qwen3.6:27b": {"compat_max_tokens": 16, "thinking": False, "num_ctx_min": 32768, "num_ctx_max": 65536},
    "deepseek-r1": {"compat_max_tokens": 64, "thinking": True, "num_ctx_min": 32768, "num_ctx_max": 131072},
    "llama3.3:70b": {"compat_max_tokens": 16, "thinking": False, "num_ctx_min": 32768, "num_ctx_max": 131072},
}
LM_STUDIO_MIN_CLAUDE_CODE_CONTEXT = 32768
LM_STUDIO_DEFAULT_CLAUDE_CODE_CONTEXT = 65536
__all__ = [name for name in globals() if name.isupper()]
