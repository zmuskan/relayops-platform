"""Run history and totals. Every number comes from recorded rows (db/operations.py)."""

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import Engine, Row

from relayops.agent.offline_model import OFFLINE_MODEL_ID
from relayops.api.params import Limit, Offset, RunStatus
from relayops.api.proposals import ProposalStatus
from relayops.db import operations


class RunListItem(BaseModel):
    """`step_ms` adds up the recorded steps: it leaves out the time spent waiting for a person."""

    run_id: UUID
    ticket_id: int
    ticket_code: str
    status: RunStatus
    failure_reason: str | None
    model_id: str | None
    offline_stand_in: bool
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    step_ms: int | None
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int
    cost_known: bool
    escalation_reasons: list[str]
    proposal_id: int | None
    proposal_status: ProposalStatus | None


class RunList(BaseModel):
    runs: list[RunListItem]
    total: int


class Timing(BaseModel):
    """Percentiles are null without samples."""

    samples: int
    p50_ms: float | None
    p95_ms: float | None


class DayCount(BaseModel):
    day: date
    runs: int


class ToolMetrics(BaseModel):
    tool: str
    calls: int
    refused: int
    failed: int
    duration: Timing


class StepMetrics(BaseModel):
    step: str
    finished: int
    failed: int
    duration: Timing


class ModelUsage(BaseModel):
    """`unpriced_runs` used tokens while no price was configured: their cost is not in the sum."""

    model_id: str | None
    offline_stand_in: bool
    runs: int
    unpriced_runs: int
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int


class OperationsSummary(BaseModel):
    since: AwareDatetime | None
    total_runs: int
    runs_by_status: dict[str, int]
    runs_by_failure: dict[str, int]
    runs_by_day: list[DayCount]
    step_time: Timing
    decision_wait: Timing
    tools: list[ToolMetrics]
    steps: list[StepMetrics]
    models: list[ModelUsage]
    proposals_by_status: dict[str, int]
    escalations_by_reason: dict[str, int]


def _timing(row: Row[Any]) -> Timing:
    return Timing(samples=row.samples, p50_ms=row.p50, p95_ms=row.p95)


def _tools(rows: Sequence[Row[Any]]) -> list[ToolMetrics]:
    return [
        ToolMetrics(
            tool=r.tool, calls=r.calls, refused=r.refused, failed=r.failed, duration=_timing(r)
        )
        for r in rows
    ]


def operations_routes(app: Engine) -> APIRouter:
    """`app` logs in as `relay_app`."""
    router = APIRouter()

    @router.get("/runs")
    def list_runs(
        status: RunStatus | None = None,
        since: AwareDatetime | None = None,
        limit: Limit = 50,
        offset: Offset = 0,
    ) -> RunList:
        with app.connect() as conn:
            rows, total = operations.run_page(conn, status, since, limit, offset)
        runs = [
            RunListItem.model_validate(
                {
                    **r._mapping,
                    "run_id": r.id,
                    "proposal_id": r.awaiting_proposal_id,
                    "offline_stand_in": r.model_id == OFFLINE_MODEL_ID,
                }
            )
            for r in rows
        ]
        return RunList(runs=runs, total=total)

    @router.get("/operations/summary")
    def summary(since: AwareDatetime | None = None) -> OperationsSummary:
        with app.connect() as conn:
            by_status = operations.runs_by_status(conn, since)
            return OperationsSummary(
                since=since,
                total_runs=sum(by_status.values()),
                runs_by_status=by_status,
                runs_by_failure=operations.runs_by_failure(conn, since),
                runs_by_day=[
                    DayCount(day=r.day, runs=r.runs) for r in operations.runs_by_day(conn, since)
                ],
                step_time=_timing(operations.step_time_per_run(conn, since)),
                decision_wait=_timing(operations.decision_wait(conn, since)),
                tools=_tools(operations.tool_metrics(conn, since)),
                steps=[
                    StepMetrics(
                        step=r.step, finished=r.finished, failed=r.failed, duration=_timing(r)
                    )
                    for r in operations.step_metrics(conn, since)
                ],
                models=[
                    ModelUsage(
                        offline_stand_in=r.model_id == OFFLINE_MODEL_ID,
                        **r._mapping,
                    )
                    for r in operations.model_usage(conn, since)
                ],
                proposals_by_status=operations.proposals_by_status(conn, since),
                escalations_by_reason=operations.escalations_by_reason(conn, since),
            )

    return router
