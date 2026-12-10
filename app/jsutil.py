"""Small helpers that keep input handling identical to the original TypeScript."""
from __future__ import annotations

from typing import Any


def utf16_len(value: str) -> int:
    """JavaScript ``string.length`` (UTF-16 code units), used for the prompt length limits."""
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def trimmed(value: Any) -> str:
    """``typeof v === 'string' ? v.trim() : ''``"""
    return value.strip() if isinstance(value, str) else ""


def clean_list(value: Any, max_items: int, max_len: int) -> list[str]:
    """Non-empty strings, trimmed, each cut to ``max_len``, at most ``max_items`` of them."""
    if not isinstance(value, list):
        return []
    items = [item.strip()[:max_len] for item in value if isinstance(item, str) and item.strip()]
    return items[:max_items]
