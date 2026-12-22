import json, sys
sys.path.insert(0, sys.argv[1])
from ciel_runtime_support.prompt_compaction import (
    PromptCompactionRuntime, PromptCompactionServices, PromptCompactionText, compact_anthropic_body_for_budget)

def estimate(value): return len(json.dumps(value, ensure_ascii=False)) // 4
def to_text(c):
    if isinstance(c, str): return c
    return " ".join(str(b.get("text") or b.get("content") or "") for b in c or [] if isinstance(b, dict))

services = PromptCompactionServices(
    text=PromptCompactionText(content_to_text=to_text, truncate=lambda t, n: t[:n],
        append_system_texts=lambda s, texts: "\n".join([str(s or ""), *texts]),
        build_summary=lambda omitted, budget: f"[summary of {len(omitted)}]",
        compact_text=lambda t: t[:4000], chunk_count=lambda o, b: 0),
    runtime=PromptCompactionRuntime(estimate_tokens=estimate, llm_compact_messages=lambda *a, **k: None,
        write_activity=lambda *a, **k: None, log=lambda *a: print(*a)))

messages = [{"role": "user", "content": "LICENSE-FIRST: handle the license before anything else"}]
for i in range(200):
    messages.append({"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "Read", "input": {"n": i}}]})
    messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": f"STEP-{i} " + "x" * 2000}]})
budget = 32768
out = compact_anthropic_body_for_budget({"messages": messages}, budget, services=services)
dumped = json.dumps(out, ensure_ascii=False)
print("in", len(messages), "out", len(out["messages"]), "final_tokens", estimate(out), "of budget", budget)
print("latest instruction kept:", "LICENSE-FIRST" in dumped, "| steps kept:", sum(f"STEP-{i} " in dumped for i in range(200)))
