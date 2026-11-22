"""The one logging setup for RelayOps."""

import logging


def setup_logging(level: str) -> None:
    """Configure root logging once; force=True so repeat calls replace old handlers."""
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )
