"""Write the API's OpenAPI document, which the web app's types are generated from.

Run: python tasks.py web-types. No database is needed: an engine connects only when used.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import create_engine

from relayops.api.app import create_app
from relayops.api.cases import case_routes
from relayops.api.console import console_routes
from relayops.api.evaluations import evaluation_routes
from relayops.api.operations import operations_routes
from relayops.api.proposals import proposal_routes


def schema_app() -> FastAPI:
    """Every route, without anything behind it."""
    unused = create_engine("postgresql+psycopg://")
    return create_app(
        lambda: None,
        None,
        case_routes(unused, unused, None),
        proposal_routes(unused),
        console_routes(
            unused,
            lambda: datetime.now(UTC),
            clock_fixed=False,
            model_id=None,
            classifier_loaded=False,
        ),
        operations_routes(unused),
        evaluation_routes(),
    )


def main(argv: list[str]) -> int:
    [target] = argv
    document = json.dumps(schema_app().openapi(), indent=2, ensure_ascii=False)
    Path(target).write_text(document + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
