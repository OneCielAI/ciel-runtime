"""Provider-neutral token estimate for request sizing.

ASCII averages about four characters per token, but CJK text is roughly one
token per character. Counting every character uniformly under-estimated a
Korean conversation several times over (Celly, 2026-10-22): Ciel judged the
same session far below the window the provider had already reported as
exceeded. Non-ASCII characters therefore count as one token each.
"""

from __future__ import annotations

import json
from typing import Any


def _character_counts(value: Any) -> tuple[int, int]:
    """ASCII and non-ASCII characters of the serialized value."""
    text = json.dumps(value, ensure_ascii=False)
    ascii_chars = len(text.encode("ascii", "ignore"))
    return ascii_chars, len(text) - ascii_chars


def _tokens(ascii_chars: int, other_chars: int) -> int:
    return max(1, ascii_chars // 4 + other_chars)


def estimate_tokens(body: Any, cache: dict[int, int] | None = None) -> int:
    if cache is not None:
        body_id = id(body)
        if body_id in cache:
            return cache[body_id]
    result = _tokens(*_character_counts(body))
    if cache is not None:
        cache[id(body)] = result
    return result


class ListPayloadEstimate:
    """``estimate_tokens({**envelope, key: items})`` kept up to date item by item.

    JSON serializes a list as its items joined by ``", "``, so the character
    counts of the whole payload are the sum of its parts. Each item is
    serialized once instead of once per candidate payload: fitting 3,000
    messages one candidate at a time took 365 s for a single request
    (OpenAI Chat route, 2026-12-22).
    """

    def __init__(self, envelope: dict[str, Any], key: str) -> None:
        self._ascii, self._other = _character_counts({**envelope, key: []})
        self._count = 0

    def _with(self, item: Any) -> tuple[int, int]:
        ascii_chars, other_chars = _character_counts(item)
        separator = 2 if self._count else 0
        return self._ascii + ascii_chars + separator, self._other + other_chars

    def tokens_with(self, item: Any) -> int:
        """The estimate if ``item`` joined the list; the list is unchanged."""
        return _tokens(*self._with(item))

    def add_within(self, item: Any, budget_tokens: int) -> bool:
        """Keep ``item`` when the payload still fits the budget with it."""
        ascii_chars, other_chars = self._with(item)
        if _tokens(ascii_chars, other_chars) > budget_tokens:
            return False
        self._ascii, self._other = ascii_chars, other_chars
        self._count += 1
        return True

    def add(self, item: Any) -> None:
        self._ascii, self._other = self._with(item)
        self._count += 1


__all__ = ["ListPayloadEstimate", "estimate_tokens"]
