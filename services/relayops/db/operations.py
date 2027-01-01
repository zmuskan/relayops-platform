"""Run history and totals for the operations screen, calculated from recorded rows only.

Everything hangs on `agent_runs`: audit events outlive a database rebuild, so events of runs
that no longer exist must not be counted. A window means "runs started since", together with
their steps, tool calls, proposals and escalations.
"""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Connection,
    Date,
    Row,
    cast,
    exists,
    func,
    select,
)

from relayops.core.calendar import IST
from relayops.db.console import count_rows
from relayops.db.tables import (
    UNPRICED,
    action_proposals,
    agent_runs,
    approvals,
    audit_events,
    escalations,
    tickets,
    tool_invocations,
)

_IS_STEP = audit_events.c.event_type.startswith("node.", autoescape=True)
_STEP_MS = cast(audit_events.c.payload["duration_ms"].astext, BigInteger)
_UNPRICED_RUN = exists(
    select(audit_events.c.id).where(
        audit_events.c.run_id == agent_runs.c.id, audit_events.c.event_type == UNPRICED
    )
)


def _since(since: datetime | None) -> list[ColumnElement[bool]]:
    return [] if since is None else [agent_runs.c.started_at >= since]


def _percentiles(value: ColumnElement[Any]) -> list[ColumnElement[Any]]:
    """Both are NULL without samples."""
    return [
        func.count(value).label("samples"),
        func.percentile_cont(0.5).within_group(value).label("p50"),
        func.percentile_cont(0.95).within_group(value).label("p95"),
    ]


# --- one line per run --------------------------------------------------------------------

_STEP_TIME = (
    select(func.sum(_STEP_MS))
    .where(audit_events.c.run_id == agent_runs.c.id, _IS_STEP)
    .scalar_subquery()
)


def run_page(
    conn: Connection, status: str | None, since: datetime | None, limit: int, offset: int
) -> tuple[Sequence[Row[Any]], int]:
    conditions = _since(since)
    if status is not None:
        conditions.append(agent_runs.c.status == status)
    calls = select(func.count()).where(tool_invocations.c.run_id == agent_runs.c.id)
    reasons = select(func.array_agg(escalations.c.reason)).where(
        escalations.c.run_id == agent_runs.c.id
    )
    query = (
        select(
            agent_runs,
            tickets.c.ticket_code,
            _STEP_TIME.label("step_ms"),
            calls.scalar_subquery().label("tool_calls"),
            func.coalesce(reasons.scalar_subquery(), []).label("escalation_reasons"),
            (~_UNPRICED_RUN).label("cost_known"),
            action_proposals.c.status.label("proposal_status"),
        )
        .join(tickets, tickets.c.id == agent_runs.c.ticket_id)
        .outerjoin(action_proposals, action_proposals.c.id == agent_runs.c.awaiting_proposal_id)
        .where(*conditions)
        .order_by(agent_runs.c.started_at.desc(), agent_runs.c.id)
        .limit(limit)
        .offset(offset)
    )
    return conn.execute(query).all(), count_rows(conn, select(agent_runs.c.id).where(*conditions))


# --- totals ------------------------------------------------------------------------------


def _counts(conn: Connection, by: ColumnElement[Any], since: datetime | None) -> dict[str, int]:
    """Runs per value of one of their columns, leaving out NULL."""
    query = select(by, func.count()).where(by.is_not(None), *_since(since)).group_by(by)
    return {key: count for key, count in conn.execute(query)}


def runs_by_status(conn: Connection, since: datetime | None) -> dict[str, int]:
    return _counts(conn, agent_runs.c.status, since)


def runs_by_failure(conn: Connection, since: datetime | None) -> dict[str, int]:
    return _counts(conn, agent_runs.c.failure_reason, since)


def runs_by_day(conn: Connection, since: datetime | None) -> Sequence[Row[date, int]]:
    """Days in the bank's time zone. Days without a run are absent."""
    day = cast(func.timezone(IST.key, agent_runs.c.started_at), Date).label("day")
    query = select(day, func.count().label("runs")).where(*_since(since)).group_by(day)
    return conn.execute(query.order_by(day)).all()


def proposals_by_status(conn: Connection, since: datetime | None) -> dict[str, int]:
    query = (
        select(action_proposals.c.status, func.count())
        .join(agent_runs, agent_runs.c.id == action_proposals.c.run_id)
        .where(*_since(since))
        .group_by(action_proposals.c.status)
    )
    return {status: count for status, count in conn.execute(query)}


def escalations_by_reason(conn: Connection, since: datetime | None) -> dict[str, int]:
    query = (
        select(escalations.c.reason, func.count())
        .join(agent_runs, agent_runs.c.id == escalations.c.run_id)
        .where(*_since(since))
        .group_by(escalations.c.reason)
    )
    return {reason: count for reason, count in conn.execute(query)}


def step_time_per_run(conn: Connection, since: datetime | None) -> Row[Any]:
    """Recorded step time of runs that are not working right now."""
    per_run = (
        select(_STEP_TIME.label("ms"))
        .select_from(agent_runs)
        .where(agent_runs.c.status != "running", *_since(since))
        .subquery()
    )
    return conn.execute(select(*_percentiles(per_run.c.ms))).one()


def decision_wait(conn: Connection, since: datetime | None) -> Row[Any]:
    """From proposal to a person's decision, once per decided proposal."""
    waited = func.extract("epoch", approvals.c.decided_at - action_proposals.c.created_at) * 1000
    return conn.execute(
        select(*_percentiles(waited))
        .select_from(approvals)
        .join(action_proposals, action_proposals.c.id == approvals.c.proposal_id)
        .join(agent_runs, agent_runs.c.id == action_proposals.c.run_id)
        .where(*_since(since))
    ).one()


def tool_metrics(conn: Connection, since: datetime | None) -> Sequence[Row[Any]]:
    """Refused calls never reached the tool, so they are neither failures nor timed."""
    allowed = tool_invocations.c.allowed
    return conn.execute(
        select(
            tool_invocations.c.tool,
            func.count().label("calls"),
            func.count().filter(~allowed).label("refused"),
            func.count().filter(allowed, tool_invocations.c.error.is_not(None)).label("failed"),
            func.percentile_cont(0.5)
            .within_group(tool_invocations.c.duration_ms)
            .filter(allowed)
            .label("p50"),
            func.percentile_cont(0.95)
            .within_group(tool_invocations.c.duration_ms)
            .filter(allowed)
            .label("p95"),
            func.count().filter(allowed).label("samples"),
        )
        .join(agent_runs, agent_runs.c.id == tool_invocations.c.run_id)
        .where(*_since(since))
        .group_by(tool_invocations.c.tool)
        .order_by(func.count().desc(), tool_invocations.c.tool)
    ).all()


def step_metrics(conn: Connection, since: datetime | None) -> Sequence[Row[Any]]:
    name = func.split_part(audit_events.c.event_type, ".", 2).label("step")
    failed = audit_events.c.event_type.endswith(".failed", autoescape=True)
    return conn.execute(
        select(
            name,
            func.count().label("finished"),
            func.count().filter(failed).label("failed"),
            *_percentiles(_STEP_MS),
        )
        .join(agent_runs, agent_runs.c.id == audit_events.c.run_id)
        .where(_IS_STEP, *_since(since))
        .group_by(name)
        .order_by(name)
    ).all()


def model_usage(conn: Connection, since: datetime | None) -> Sequence[Row[Any]]:
    """Per model, so that one unpriced run does not hide what the others cost."""
    return conn.execute(
        select(
            agent_runs.c.model_id,
            func.count().label("runs"),
            func.count().filter(_UNPRICED_RUN).label("unpriced_runs"),
            func.sum(agent_runs.c.input_tokens).label("input_tokens"),
            func.sum(agent_runs.c.output_tokens).label("output_tokens"),
            func.sum(agent_runs.c.cost_usd_micros).label("cost_usd_micros"),
        )
        .where(*_since(since))
        .group_by(agent_runs.c.model_id)
        .order_by(agent_runs.c.model_id)
    ).all()
