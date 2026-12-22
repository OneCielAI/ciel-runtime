"""Protocol-aware prompt compaction policies."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Any, Callable

from .context_compaction import ContextCompactionFailed
from .context_summary_policy import compact_instruction_kind, native_compact_text, semantic_payload_cost
from .media_payload import opaque_media
from .prompt_injection import RUNTIME_SYSTEM_CONTEXT_MARKER
from .protocols.conversation_turn_policy import SYSTEM_REMINDER_BLOCK_RE


@dataclass(frozen=True, slots=True)
class PromptCompactionText:
    content_to_text: Callable[..., str]
    compact_text: Callable[..., str]
    build_summary: Callable[..., str]
    append_system_texts: Callable[..., Any]
    truncate: Callable[..., str]
    chunk_count: Callable[..., int]


@dataclass(frozen=True, slots=True)
class PromptCompactionRuntime:
    estimate_tokens: Callable[..., int]
    llm_compact_messages: Callable[..., list[dict[str, Any]] | None]
    write_activity: Callable[..., Any]
    log: Callable[[str, str], Any]
    # An item-by-item estimate of a list payload (token_estimate.ListPayloadEstimate).
    # None keeps measuring every candidate payload with ``estimate_tokens``.
    list_estimate: Callable[[dict[str, Any], str], Any] | None = None


@dataclass(frozen=True, slots=True)
class PromptCompactionServices:
    text: PromptCompactionText
    runtime: PromptCompactionRuntime


class _WholePayloadFit:
    """The list-estimate contract for an estimator that only measures whole payloads."""

    def __init__(self, estimate_tokens: Callable[..., int], envelope: dict[str, Any], key: str) -> None:
        self._estimate, self._envelope, self._key = estimate_tokens, envelope, key
        self._items: list[Any] = []

    def add(self, item: Any) -> None:
        self._items.append(item)

    def add_within(self, item: Any, budget_tokens: int) -> bool:
        if self._estimate({**self._envelope, self._key: [*self._items, item]}) > budget_tokens:
            return False
        self._items.append(item)
        return True


def _budget_suffix_start(
    body: dict[str, Any],
    key: str,
    items: list[dict[str, Any]],
    budget_tokens: int,
    estimate_tokens: Callable[..., int],
) -> int:
    """Find the longest fitting suffix using a monotone payload-size estimate.

    Removing list items cannot increase the real JSON-based estimate. Search
    that boundary without repeatedly serializing every growing suffix. The
    end index is a sentinel (no nonempty suffix fits), not an empty-payload
    estimate: callers retain their existing last-item fallback in that case.
    """
    low, high = 0, len(items)
    while low < high:
        middle = (low + high) // 2
        candidate = dict(body)
        candidate[key] = items[middle:]
        if estimate_tokens(candidate) <= budget_tokens:
            high = middle
        else:
            low = middle + 1
    return low


def compact_chat_messages_for_budget(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    budget_tokens: int,
    *,
    provider: str = "",
    model: str = "",
    pcfg: dict[str, Any] | None = None,
    full_compact_request: bool = False,
    wire: str | None = None,
    services: PromptCompactionServices,
) -> list[dict[str, Any]]:
    if not messages:
        return messages
    # Native checkpoint requests get their own upstream attempt first. A local
    # estimate is not proof that semantic recovery is necessary.
    if full_compact_request and not (pcfg or {}).get("_context_compact_context_rejected"):
        return messages
    text = services.text
    runtime = services.runtime
    budget_tokens = max(8192, budget_tokens)
    initial_tokens = runtime.estimate_tokens({"messages": messages, "tools": tools})
    if initial_tokens <= budget_tokens:
        return messages
    if full_compact_request and pcfg is not None and provider and model:
        compacted_by_llm = runtime.llm_compact_messages(
            provider,
            model,
            pcfg,
            messages,
            budget_tokens,
            wire=wire or "ollama",
        )
        if compacted_by_llm:
            final_tokens = runtime.estimate_tokens({"messages": compacted_by_llm, "tools": []})
            if final_tokens <= budget_tokens:
                return compacted_by_llm
            raise ContextCompactionFailed("final_reduce_exceeds_budget")

    def compact_message(message: dict[str, Any], max_chars: int, prefix: str) -> dict[str, Any]:
        role = str(message.get("role") or "user")
        if role not in ("system", "user", "assistant", "tool"):
            role = "user"
        content = message.get("content")
        content_text = content if isinstance(content, str) else text.content_to_text(content)
        out: dict[str, Any] = {"role": role}
        if message.get("name"):
            out["name"] = str(message.get("name"))
        out["content"] = text.truncate(f"{prefix}\n{content_text}", max(256, max_chars))
        return out

    def hard_cap(
        system_messages: list[dict[str, Any]],
        latest_message: dict[str, Any] | None,
        omitted_messages: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        summary_text = text.build_summary(omitted_messages, max(8192, budget_tokens // 2))
        summary_prefix = (
            "[ciel-runtime context guard: older conversation history and oversized retained messages were "
            "compacted because they exceeded the provider context budget.]"
        )
        latest_prefix = "[Latest retained message compacted because the previous payload exceeded the provider context budget.]"
        system_chars = max(512, min(8192, budget_tokens))
        summary_chars = max(512, min(4096, budget_tokens))
        latest_chars = max(1024, budget_tokens * 4)
        last_candidate: list[dict[str, Any]] = []
        for _ in range(10):
            per_system_chars = max(256, system_chars // max(1, len(system_messages)))
            capped_systems = [
                compact_message(message, per_system_chars, "[System message compacted for context budget.]")
                for message in system_messages
            ]
            summary_message = {
                "role": "user",
                "content": text.truncate(f"{summary_prefix}\n{summary_text}", summary_chars),
            }
            candidate = [*capped_systems, summary_message]
            base_tokens = runtime.estimate_tokens({"messages": candidate, "tools": tools})
            remaining_chars = max(256, (budget_tokens - base_tokens) * 4 - 1024)
            if latest_message is not None:
                candidate.append(compact_message(latest_message, min(latest_chars, remaining_chars), latest_prefix))
            last_candidate = candidate
            if runtime.estimate_tokens({"messages": candidate, "tools": tools}) <= budget_tokens:
                return candidate
            system_chars = max(256, system_chars // 2)
            summary_chars = max(256, summary_chars // 2)
            latest_chars = max(256, latest_chars // 2)
        return last_candidate

    system_messages = [message for message in messages if message.get("role") == "system"]
    non_system = [message for message in messages if message.get("role") != "system"]
    first_user = next((message for message in non_system if message.get("role") == "user"), None)
    preserved_tail: list[dict[str, Any]] = []
    omitted_reversed: list[dict[str, Any]] = []
    summary: dict[str, Any] = {
        "role": "user",
        "content": (
            "[ciel-runtime context guard: older conversation messages were omitted because the provider context "
            "budget would be exceeded. Large file contents and prior Write/Edit inputs were truncated. "
            "Use Read on specific files if exact old content is needed.]"
        ),
    }
    fixed_prefix = list(system_messages)
    if first_user is not None:
        fixed_prefix.append(first_user)
    fixed_prefix.append(summary)
    fit = (runtime.list_estimate({"tools": tools}, "messages") if runtime.list_estimate
           else _WholePayloadFit(runtime.estimate_tokens, {"tools": tools}, "messages"))
    for message in fixed_prefix:
        fit.add(message)
    for message in reversed(non_system):
        if first_user is not None and message is first_user:
            continue
        if fit.add_within(message, budget_tokens):
            preserved_tail.append(message)
        else:
            omitted_reversed.append(message)
    if first_user is None:
        fixed_prefix = [*system_messages, summary]
    omitted_messages = list(reversed(omitted_reversed))
    summary["content"] = text.build_summary(omitted_messages, budget_tokens)
    compacted = fixed_prefix + list(reversed(preserved_tail))
    while runtime.estimate_tokens({"messages": compacted, "tools": tools}) > budget_tokens and preserved_tail:
        omitted_messages.append(preserved_tail.pop())
        summary["content"] = text.build_summary(omitted_messages, budget_tokens)
        compacted = fixed_prefix + list(reversed(preserved_tail))
    if runtime.estimate_tokens({"messages": compacted, "tools": tools}) > budget_tokens:
        latest_message = next((message for message in reversed(non_system) if isinstance(message, dict)), None)
        omitted_for_hard_cap = [
            message
            for message in messages
            if message not in system_messages and (latest_message is None or message is not latest_message)
        ]
        compacted = hard_cap(system_messages, latest_message, omitted_for_hard_cap)
    final_tokens = runtime.estimate_tokens({"messages": compacted, "tools": tools})
    runtime.log(
        "WARN",
        f"compacted ollama payload messages {len(messages)}->{len(compacted)} tokens {initial_tokens}->{final_tokens} budget={budget_tokens}",
    )
    chunk_count = text.chunk_count(omitted_messages, budget_tokens)
    if chunk_count and (provider or model):
        runtime.write_activity(
            provider or "provider",
            model,
            chunks=chunk_count,
            parallel_sessions=1,
            tokens=initial_tokens,
            final_tokens=final_tokens,
            budget=budget_tokens,
            omitted_messages=len(omitted_messages),
            retained_messages=len(compacted),
        )
    return compacted


RESPONSES_CALL_TYPES = ("function_call", "custom_tool_call")
RESPONSES_OUTPUT_TYPES = ("function_call_output", "custom_tool_call_output")


def responses_item_as_message(item: dict[str, Any]) -> dict[str, Any]:
    """Project one Responses input item into the shape the summary builder reads.

    The chunked context-guard summary is written against ``role``/``content``
    messages. Responses carries the same conversation as typed items, so the
    projection exists only so one summariser serves both wires.
    """

    item_type = str(item.get("type") or "")
    if item_type == "message":
        return {"role": str(item.get("role") or "user"), "content": item.get("content")}
    if item_type in RESPONSES_CALL_TYPES:
        return {
            "role": "assistant",
            "content": item.get("input") if item.get("arguments") is None else item.get("arguments"),
            "tool_calls": [dict(item)],
            "name": item.get("name"),
            "tool_call_id": item.get("call_id"),
        }
    if item_type in RESPONSES_OUTPUT_TYPES:
        return {"role": "tool", "content": item.get("output"), "tool_call_id": item.get("call_id")}
    return {"role": "assistant", "content": dict(item)}


def responses_tail_is_safe(items: list[dict[str, Any]], start: int) -> bool:
    """Report whether cutting before ``start`` leaves every kept pair intact.

    A tool output replayed without the call it answers is not valid Responses
    input, so a tail may not begin inside a call/output pair.
    """

    retained_calls = {
        str(item.get("call_id") or "")
        for item in items[start:]
        if str(item.get("type") or "") in RESPONSES_CALL_TYPES
    }
    return not any(
        str(item.get("type") or "") in RESPONSES_OUTPUT_TYPES
        and str(item.get("call_id") or "") not in retained_calls
        for item in items[start:]
    )


def responses_stable_checkpoint_start(
    items: list[dict[str, Any]], start: int, checkpoint_items: int
) -> int:
    """Move an omitted-prefix boundary onto a stable, pair-safe checkpoint.

    A Responses cache reuses an exact prefix.  Advancing the ordinary sliding
    boundary by a few items on every turn regenerates the summary at item zero
    and invalidates that prefix.  Rounding the boundary forward means appended
    turns reuse the same summary until they cross the next checkpoint.

    Moving forward is conservative for the wire budget: it summarizes more old
    input and retains less verbatim history.  The final item is always retained,
    and a checkpoint never leaves a tool output without its matching call.
    """

    try:
        width = max(0, int(checkpoint_items or 0))
    except (TypeError, ValueError):
        width = 0
    if width <= 1 or start <= 0 or start >= len(items):
        return start
    checkpoint = ((start + width - 1) // width) * width
    if checkpoint >= len(items):
        return start
    while checkpoint < len(items) and not responses_tail_is_safe(items, checkpoint):
        checkpoint += 1
    return checkpoint if checkpoint < len(items) else start


def responses_compact_instruction_index(items: list[dict[str, Any]]) -> int | None:
    """Only the newest user instruction can request a native checkpoint."""
    for index in range(len(items) - 1, -1, -1):
        item = items[index]
        if not isinstance(item, dict) or str(item.get("type") or "").endswith("_output"):
            return None
        if item.get("role") == "user":
            return index if compact_instruction_kind(native_compact_text(item.get("content"))) else None
    return None


def compact_responses_input_for_budget(
    body: dict[str, Any],
    budget_tokens: int,
    *,
    provider: str = "",
    model: str = "",
    stable_prefix_checkpoint_items: int = 0,
    pcfg: dict[str, Any] | None = None,
    full_compact_request: bool = False,
    semantic_input: list[Any] | None = None,
    services: PromptCompactionServices,
) -> dict[str, Any]:
    """Fit a Responses ``input`` array inside the target model's budget.

    The Anthropic and chat wires have had this since the context guard was
    written; Responses did not, so a session carried across a model change kept
    a history the new window cannot hold. The upstream then rejects every turn
    with ``context_length_exceeded``, and the client's own recovery drops one
    history item per round trip, which does not converge on a transcript whose
    bulk is a handful of very large tool outputs.

    Same policy as the other wires: keep the newest items that fit, replace the
    rest with the deterministic chunked summary, and never split a call from
    its output.
    """

    items = body.get("input")
    if not isinstance(items, list) or not items:
        return body
    typed = [item for item in items if isinstance(item, dict)]
    if len(typed) != len(items):
        return body
    text = services.text
    runtime = services.runtime
    budget_tokens = max(8192, budget_tokens)
    if full_compact_request:
        # Semantic checkpoint only. The deterministic guard below belongs to the
        # byte-limit caller and must never run on unrepaired raw source items.
        source = semantic_input if isinstance(semantic_input, list) else typed
        if not source or not all(isinstance(item, dict) for item in source):
            return body
        instruction_index = responses_compact_instruction_index(source)
        # A previous_response_id input may be a delta of server-held history,
        # so the visible items are not the complete semantic source.
        if (instruction_index is None or body.get("previous_response_id")
                or pcfg is None or not provider or not model
                or not pcfg.get("_context_compact_context_rejected")):
            return body
        messages = ([{"role": "system", "content": body["instructions"]}]
                    if body.get("instructions") else [])
        for index, item in enumerate(source):
            # Every field, argument, output, image and opaque item stays intact;
            # historical system/developer items are data in the map stage.
            messages.append(dict(item) if index == instruction_index
                            else {"role": "assistant", "content": dict(item)})
        compacted = runtime.llm_compact_messages(
            provider, model, pcfg, messages, budget_tokens, wire="responses",
        )
        if not compacted:
            return body
        out = {key: value for key, value in body.items()
               if key not in {"tools", "tool_choice", "parallel_tool_calls"}}
        out["input"] = [
            {"role": "user", "content": [{"type": "input_text", "text": message["content"]}]}
            for message in compacted if message.get("role") != "system"
        ]
        if semantic_payload_cost(out, runtime.estimate_tokens) > budget_tokens:
            raise ContextCompactionFailed("final_reduce_exceeds_budget")
        return out
    initial_tokens = runtime.estimate_tokens(body)
    if initial_tokens <= budget_tokens:
        return body

    summary_budget = max(1024, min(24576, budget_tokens // 10))
    tail_budget = max(8192, budget_tokens - summary_budget)
    tail_start = _budget_suffix_start(body, "input", typed, tail_budget, runtime.estimate_tokens)
    while tail_start < len(typed) and not responses_tail_is_safe(typed, tail_start):
        tail_start += 1
    if tail_start >= len(typed):
        tail_start = len(typed) - 1
        while tail_start > 0 and not responses_tail_is_safe(typed, tail_start):
            tail_start -= 1
    tail_start = responses_stable_checkpoint_start(
        typed, tail_start, stable_prefix_checkpoint_items
    )

    def projected(omitted: list[dict[str, Any]]) -> dict[str, Any]:
        summary = text.build_summary(
            [responses_item_as_message(item) for item in omitted], budget_tokens
        )
        return {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": summary}],
        }

    tail = typed[tail_start:]
    out = dict(body)
    out["input"] = [projected(typed[:tail_start]), *tail]
    while runtime.estimate_tokens(out) > budget_tokens and len(tail) > 1:
        tail = tail[1:]
        while tail and not responses_tail_is_safe(tail, 0):
            tail = tail[1:]
        if not tail:
            tail = [typed[-1]]
            break
        next_start = responses_stable_checkpoint_start(
            typed,
            len(typed) - len(tail),
            stable_prefix_checkpoint_items,
        )
        tail = typed[next_start:]
        out["input"] = [projected(typed[: len(typed) - len(tail)]), *tail]
    final_tokens = runtime.estimate_tokens(out)
    runtime.log(
        "WARN",
        f"compacted responses payload provider={provider} model={model} "
        f"items {len(typed)}->{len(out['input'])} tokens {initial_tokens}->{final_tokens} budget={budget_tokens}",
    )
    omitted = typed[: len(typed) - len(tail)]
    chunk_count = text.chunk_count(
        [responses_item_as_message(item) for item in omitted], budget_tokens
    )
    if chunk_count and (provider or model):
        runtime.write_activity(
            provider or "provider",
            model,
            chunks=chunk_count,
            parallel_sessions=1,
            tokens=initial_tokens,
            final_tokens=final_tokens,
            budget=budget_tokens,
            omitted_messages=len(omitted),
            retained_messages=len(out["input"]),
        )
    return out


def _context_window_tokens(pcfg: dict[str, Any] | None) -> int | None:
    """The model's whole context window, when the config states one."""

    limits = []
    for key in ("context_window", "max_model_len"):
        raw = (pcfg or {}).get(key)
        if isinstance(raw, bool):
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            limits.append(value)
    return min(limits) if limits else None


def anthropic_message_has_tool_result(message: dict[str, Any]) -> bool:
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_result"
        for block in content
    )


def anthropic_safe_tail_start(message: dict[str, Any]) -> bool:
    return str(message.get("role") or "") == "user" and not anthropic_message_has_tool_result(message)


def anthropic_instruction_text(message: dict[str, Any]) -> str:
    """What a person asked for in this message; runtime context is not a request.

    The router sends native system-role blocks as user messages, and the CLI
    adds reminder blocks as user text. Neither may displace the instruction.
    """
    if not anthropic_safe_tail_start(message) or message.get("isMeta") is True:
        return ""
    content = message.get("content")
    blocks = [content] if isinstance(content, str) else content if isinstance(content, list) else []
    texts = [str(block.get("text") or "") if isinstance(block, dict) else str(block) for block in blocks
             if isinstance(block, str) or isinstance(block, dict) and block.get("type") == "text"]
    parts = [SYSTEM_REMINDER_BLOCK_RE.sub("", part).strip() for part in texts]
    return "\n".join(part for part in parts if part and not part.startswith(RUNTIME_SYSTEM_CONTEXT_MARKER))


def _anthropic_tail_boundaries(messages: list[dict[str, Any]], instruction_at: int | None) -> set[int]:
    """Suffixes must keep every retained result's call, including parallel calls.

    A tool loop has no new plain user message. An assistant call after the
    newest instruction is a valid boundary because that instruction is sent
    before it; advancing only to plain user messages would discard the entire
    tool history.
    """
    required: set[str] = set()
    boundaries: set[int] = set()
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        for block in blocks:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                required.add(str(block.get("tool_use_id") or ""))
        for block in blocks:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                required.discard(str(block.get("id") or ""))
        follows_instruction = instruction_at is not None and index > instruction_at
        if not required and (anthropic_safe_tail_start(message)
                             or follows_instruction and message.get("role") == "assistant"):
            boundaries.add(index)
    return boundaries


def compact_anthropic_body_for_budget(
    body: dict[str, Any],
    budget_tokens: int,
    *,
    provider: str = "",
    model: str = "",
    pcfg: dict[str, Any] | None = None,
    full_compact_request: bool = False,
    wire: str = "anthropic",
    services: PromptCompactionServices,
) -> dict[str, Any]:
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return body
    typed_messages = [message for message in messages if isinstance(message, dict)]
    if len(typed_messages) != len(messages):
        return body
    text = services.text
    runtime = services.runtime
    budget_tokens = max(8192, budget_tokens)
    rejected = bool((pcfg or {}).get("_context_compact_context_rejected"))
    # Routed Claude checkpoints above 95% of the smallest configured window
    # use semantic chunking. Smaller checkpoints retain upstream handling;
    # ordinary turns retain their existing preflight policy.
    window = (
        _context_window_tokens(pcfg)
        if (pcfg or {}).get("_context_compact_native_over_window")
        else None
    )
    # Leave headroom for injected events and upstream token-accounting drift.
    # This applies only to recognized routed Claude checkpoints; it never
    # rewrites ordinary opted-out turns or native Anthropic compaction.
    threshold = window * 95 // 100 if window is not None else None
    if full_compact_request and not rejected:
        if threshold is None or runtime.estimate_tokens(body) <= threshold:
            return body
        text_only, media = opaque_media(body)
        if media.images and runtime.estimate_tokens(text_only) <= window:
            # Only encoded image bytes put this checkpoint past the window, and
            # their visual cost is unknown here. Let the upstream decide; a real
            # overflow still returns the no-output rejection that recovers.
            runtime.log(
                "INFO",
                "context_compact_native_media_forwarded "
                f"provider={provider} images={media.images} "
                f"encoded_image_bytes={media.encoded_bytes} window={window}",
            )
            return body
    initial_tokens = runtime.estimate_tokens(body)
    over_window = threshold is not None and initial_tokens > threshold
    if (pcfg or {}).get("_context_compact_only_if_over_window") and not over_window:
        # The provider opted out of preflight; only the window guard may act.
        return body
    if initial_tokens <= budget_tokens and not (full_compact_request and over_window):
        return body
    if (full_compact_request or over_window) and pcfg is not None and provider and model:
        envelope = {key: value for key, value in body.items()
                    if key not in {"messages", "tools", "tool_choice", "parallel_tool_calls"}}
        semantic_budget = max(1, budget_tokens - semantic_payload_cost(envelope, runtime.estimate_tokens))
        compact_messages = runtime.llm_compact_messages(
            provider,
            model,
            pcfg,
            typed_messages,
            semantic_budget,
            # Raw native blocks, but summaries go to the provider's own wire.
            wire=wire,
        )
        if compact_messages:
            compacted = dict(body)
            compacted["messages"] = compact_messages
            compacted["tools"] = []
            compacted.pop("tool_choice", None)
            compacted.pop("parallel_tool_calls", None)
            final_tokens = runtime.estimate_tokens(compacted)
            if final_tokens <= budget_tokens:
                return compacted
            raise ContextCompactionFailed("final_reduce_exceeds_budget")

    summary_budget = max(1024, min(24576, budget_tokens // 10))
    tail_budget = max(8192, budget_tokens - summary_budget)
    # The newest plain user message is the instruction the tool loop is working
    # on. It stays verbatim even when the loop alone fills the window.
    instruction_at = next((index for index in range(len(typed_messages) - 1, -1, -1)
                           if anthropic_instruction_text(typed_messages[index])), None)
    if instruction_at is None:
        instruction_at = next((index for index in range(len(typed_messages) - 1, -1, -1)
                               if anthropic_safe_tail_start(typed_messages[index])), None)

    def suffix_cost(candidate: dict[str, Any]) -> int:
        """Charge the kept instruction to every suffix that starts after it."""
        rows = candidate["messages"]
        if instruction_at is not None and len(rows) < len(typed_messages) - instruction_at:
            candidate = {**candidate, "messages": [typed_messages[instruction_at], *rows]}
        return runtime.estimate_tokens(candidate)

    tail_start = _budget_suffix_start(body, "messages", typed_messages, tail_budget, suffix_cost)
    boundaries = _anthropic_tail_boundaries(typed_messages, instruction_at)
    ordered_boundaries = sorted(boundaries)
    out = dict(body)

    def project(start: int) -> int:
        """Fill ``out`` with the history from ``start``; return the next boundary."""
        nonlocal tail, omitted
        keep = [] if instruction_at is None or instruction_at >= start else [typed_messages[instruction_at]]
        window = typed_messages[start:]
        if start not in boundaries and anthropic_message_has_tool_result(window[0]):
            # No call precedes this result, so it can only be sent as text.
            flat = text.compact_text(text.content_to_text(window[0].get("content")))
            window = [{"role": "user", "content": flat}, *window[1:]]
        tail = [*keep, *window]
        omitted = [message for index, message in enumerate(typed_messages[:start])
                   if not keep or index != instruction_at]
        out["messages"] = tail
        out["system"] = text.append_system_texts(
            body.get("system"), [text.build_summary(omitted, budget_tokens)]
        )
        position = bisect_right(ordered_boundaries, start)
        return ordered_boundaries[position] if position < len(ordered_boundaries) else len(typed_messages)

    tail: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    position = bisect_left(ordered_boundaries, tail_start)
    if position < len(ordered_boundaries):
        start = ordered_boundaries[position]
    else:
        # No complete exchange fits: the newest one is cut down to text below.
        start = ordered_boundaries[-1] if ordered_boundaries else len(typed_messages) - 1
    following = project(start)
    while runtime.estimate_tokens(out) > budget_tokens and following < len(typed_messages):
        following = project(following)
    final_tokens = runtime.estimate_tokens(out)
    if final_tokens > budget_tokens:
        compact_summary = text.build_summary(omitted, max(8192, budget_tokens // 2))
        out["system"] = text.append_system_texts(
            body.get("system"),
            [text.truncate(compact_summary, max(4096, budget_tokens * 2))],
        )
        final_tokens = runtime.estimate_tokens(out)
    if final_tokens > budget_tokens and tail:
        base_without_messages = dict(out)
        base_without_messages["messages"] = []
        remaining_chars = max(1024, (budget_tokens - runtime.estimate_tokens(base_without_messages)) * 4 - 1024)
        latest = tail[-1]
        latest_role = str(latest.get("role") or "unknown")
        latest_text = text.content_to_text(latest.get("content"))
        # Truncation cuts the end, so the instruction leads the merged text.
        lead = ""
        if instruction_at is not None and latest is not typed_messages[instruction_at]:
            lead = text.content_to_text(typed_messages[instruction_at].get("content")) + "\n"
        out["messages"] = [{
            "role": "user",
            "content": text.truncate(
                f"{lead}[Latest retained message compacted from role={latest_role} because it alone exceeded the provider context budget.]\n{latest_text}",
                remaining_chars,
            ),
        }]
        final_tokens = runtime.estimate_tokens(out)
    runtime.log(
        "WARN",
        f"compacted anthropic payload messages {len(typed_messages)}->{len(out.get('messages') or [])} tokens {initial_tokens}->{final_tokens} budget={budget_tokens}",
    )
    chunk_count = text.chunk_count(omitted, budget_tokens)
    if chunk_count and (provider or model):
        runtime.write_activity(
            provider or "provider",
            model or str(body.get("model") or ""),
            chunks=chunk_count,
            parallel_sessions=1,
            tokens=initial_tokens,
            final_tokens=final_tokens,
            budget=budget_tokens,
            omitted_messages=len(omitted),
            retained_messages=len(out.get("messages") or []),
        )
    return out
