"""Phase 1 demo: show on the DEV database that audit_events is append-only.

Run: python tasks.py demo. Each step prints what was attempted and what Postgres did.
Exit code 0 only if every expectation held. Leaves one 'demo.phase1' audit event behind
per run (the table is append-only by design).
"""

from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from relayops.core.config import load_settings, role_url
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import passwords_from

PERMISSION_DENIED = "42501"  # missing privilege (runtime roles)
TRIGGER_RAISED = "P0001"  # append-only trigger (even the owner)


@dataclass(frozen=True)
class Step:
    role: str
    description: str
    statement: str
    expected_sqlstate: str


STEPS = (
    Step(
        "relay_app",
        "UPDATE an audit event",
        "UPDATE audit_events SET actor = 'x' WHERE id = :id",
        PERMISSION_DENIED,
    ),
    Step(
        "relay_app",
        "DELETE an audit event",
        "DELETE FROM audit_events WHERE id = :id",
        PERMISSION_DENIED,
    ),
    Step("relay_app", "TRUNCATE audit_events", "TRUNCATE audit_events", PERMISSION_DENIED),
    Step(
        "owner",
        "UPDATE an audit event",
        "UPDATE audit_events SET actor = 'x' WHERE id = :id",
        TRIGGER_RAISED,
    ),
    Step(
        "owner", "DELETE an audit event", "DELETE FROM audit_events WHERE id = :id", TRIGGER_RAISED
    ),
    Step("owner", "TRUNCATE audit_events", "TRUNCATE audit_events", TRIGGER_RAISED),
    Step(
        "relay_readonly",
        "INSERT an audit event",
        "INSERT INTO audit_events (actor, event_type) VALUES ('x', 'y')",
        PERMISSION_DENIED,
    ),
)


def insert_demo_event(conn: Connection) -> int:
    event_id = conn.execute(
        text(
            "INSERT INTO audit_events (actor, event_type, payload) "
            "VALUES ('demo', 'demo.phase1', '{\"note\": \"phase 1 demo\"}') RETURNING id"
        )
    ).scalar_one()
    conn.commit()
    return int(event_id)


def attempt(engine: Engine, step: Step, event_id: int) -> bool:
    """Run one step; print the outcome; return True if it matched the expectation."""
    with engine.connect() as conn:
        try:
            conn.execute(text(step.statement), {"id": event_id})
        except DBAPIError as exc:
            code = getattr(exc.orig, "sqlstate", None)
            print(f"  {step.role:<15} {step.description:<24} -> blocked ({code})")
            return code == step.expected_sqlstate
        conn.rollback()
    print(f"  {step.role:<15} {step.description:<24} -> ALLOWED")
    return False


def main() -> int:
    settings = load_settings()
    owner_url = settings.owner_database_url.get_secret_value()
    passwords = passwords_from(settings)
    engines = {
        role: create_engine_for(role_url(owner_url, role, passwords[role]))
        for role in ("relay_app", "relay_readonly")
    }
    engines["owner"] = create_engine_for(psycopg_url(owner_url))
    print("RelayOps Phase 1 demo - audit_events is append-only (dev database)")
    with engines["relay_app"].connect() as conn:
        event_id = insert_demo_event(conn)
    print(f"  {'relay_app':<15} {'INSERT an audit event':<24} -> ok (id {event_id})")
    try:
        results = [attempt(engines[step.role], step, event_id) for step in STEPS]
    finally:
        for engine in engines.values():
            engine.dispose()
    passed = all(results)
    print("All expectations held." if passed else "UNEXPECTED RESULT - see above.")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
