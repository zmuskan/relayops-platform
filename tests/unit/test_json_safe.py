import json

from relayops.core.json_safe import MAX_LOGGED_CHARS, json_safe, loggable


def test_values_jsonb_rejects_are_replaced() -> None:
    safe = json_safe({"a\x00": ["b\x00", "\ud800", float("nan"), float("inf")]})

    assert safe == {"a\ufffd": ["b\ufffd", "?", "nan", "inf"]}
    json.dumps(safe, allow_nan=False).encode("utf-8")


def test_ordinary_values_are_unchanged() -> None:
    value = {"text": "₹8,500", "n": 1, "f": 1.5, "ok": True, "none": None, "list": [1]}

    assert json_safe(value) == value
    assert loggable(value) == value


def test_deep_nesting_is_cut_instead_of_failing() -> None:
    value: list[object] = []
    for _ in range(100_000):
        value = [value]

    assert "nested too deeply" in str(json_safe(value))


def test_oversized_value_is_logged_as_a_preview() -> None:
    logged = loggable({"query": "x" * 1_000_000})

    assert len(logged["truncated"]) == MAX_LOGGED_CHARS
    assert logged["original_chars"] > 1_000_000
