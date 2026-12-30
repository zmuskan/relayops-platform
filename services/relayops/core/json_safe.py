"""Make untrusted JSON storable, so a hostile argument can never prevent its own audit row."""

import json
import math
from typing import Any

MAX_LOGGED_CHARS = 4000
MAX_DEPTH = 50


def json_safe(value: Any, depth: int = 0) -> Any:
    """Replace what `jsonb` rejects: NUL characters, lone surrogates and non-finite numbers.

    Nesting is cut at MAX_DEPTH, so no argument can exhaust the stack.
    """
    if depth > MAX_DEPTH:
        return "nested too deeply"
    if isinstance(value, str):
        return value.replace("\x00", "\ufffd").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {json_safe(str(key)): json_safe(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(item, depth + 1) for item in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return json_safe(str(value), depth + 1)


def loggable(value: Any) -> Any:
    """`json_safe`, with an oversized value cut to a preview."""
    safe = json_safe(value)
    text = json.dumps(safe, ensure_ascii=False)
    if len(text) <= MAX_LOGGED_CHARS:
        return safe
    return {"truncated": text[:MAX_LOGGED_CHARS], "original_chars": len(text)}
