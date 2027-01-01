"""The web app's types are generated from the committed OpenAPI document."""

from pathlib import Path

from relayops.api.schema import main

COMMITTED = Path(__file__).resolve().parents[2] / "apps" / "web" / "openapi.json"


def test_the_committed_schema_is_current(tmp_path: Path) -> None:
    """If this fails: python tasks.py web-types"""
    fresh = tmp_path / "openapi.json"
    main([str(fresh)])

    assert COMMITTED.read_text("utf-8") == fresh.read_text("utf-8")
