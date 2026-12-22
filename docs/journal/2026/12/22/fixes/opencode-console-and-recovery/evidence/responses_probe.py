"""Which Claude Code request shapes the local Responses projection refuses."""
import os
import sys
import tempfile

os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ciel-probe-")
sys.path.insert(0, sys.argv[1])
from ciel_runtime_support.protocols.openai_responses import anthropic_messages_to_openai_responses as project  # noqa: E402

call = {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "x"}}]}
result = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"}]}
base = {"model": "m", "max_tokens": 100, "stream": True, "messages": [{"role": "user", "content": "hi"}]}
shapes = {
    "plain": {},
    "context_management": {"context_management": {"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]}},
    "thinking_enabled_budget": {"thinking": {"type": "enabled", "budget_tokens": 1024}},
    "thinking_history": {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "t", "signature": "s"}, {"type": "text", "text": "a"}]},
        {"role": "user", "content": "go"}]},
    "tool_error": {"messages": [{"role": "user", "content": "hi"}, call, {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "boom", "is_error": True}]}]},
    "metadata_json_user_id": {"metadata": {"user_id": "u" * 120}},
    "cache_control_system": {"system": [{"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}]},
    "message_role_system": {"messages": [{"role": "user", "content": "hi"}, call, result,
                                         {"role": "system", "content": "note"}]},
}
for name, extra in shapes.items():
    try:
        request = {**base, **extra}
        if len(sys.argv) > 2:
            from ciel_runtime_support.protocols.claude_client_responses import localize_for_responses
            request = localize_for_responses(request)
        project(request, "m", strict=True)
        print("ok   ", name)
    except (TypeError, ValueError) as error:
        print("FAIL ", name, "->", str(error)[:120])
