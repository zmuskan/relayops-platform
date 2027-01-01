"""Process entry point. Run: uvicorn --factory relayops.api.main:build_app"""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime

import anyio
from fastapi import FastAPI
from sqlalchemy import Engine, func, select

from relayops.agent.checkpoints import ThreadedPostgresSaver, checkpoint_pool
from relayops.agent.metering import prices_from
from relayops.agent.offline_model import OfflineModel
from relayops.agent.policies import check_policies_current
from relayops.agent.service import AgentService
from relayops.api.app import create_app
from relayops.api.cases import case_routes
from relayops.api.console import console_routes
from relayops.api.evaluations import evaluation_routes
from relayops.api.operations import operations_routes
from relayops.api.proposals import proposal_routes
from relayops.core.config import (
    LLMSettings,
    Settings,
    load_llm_settings,
    load_ml_settings,
    load_settings,
    role_url,
)
from relayops.core.llm import LLMClient, LLMUnavailable, llm_from_settings
from relayops.core.logging import setup_logging
from relayops.db.engine import create_engine_for, ping
from relayops.db.roles import passwords_from
from relayops.mcp_server.launch import server_parameters
from relayops.ml.inference import IntentClassifier, load_intent_classifier
from relayops.rag.factory import build_retriever, load_rag_config

logger = logging.getLogger(__name__)

SINGLE_PROCESS_LOCK = 7_203_006  # an arbitrary key, used for nothing else


class AlreadyRunning(Exception):
    """Another API process uses this database. At startup it would stop that one's runs."""


def choose_model(settings: LLMSettings) -> LLMClient | None:
    """None if no model is configured: the API then serves reads only."""
    if settings.llm_provider == "offline":
        return OfflineModel()
    try:
        return llm_from_settings(settings)
    except LLMUnavailable as exc:
        logger.warning("agent disabled: %s", exc)
        return None


def clock(settings: Settings) -> datetime:
    """ "Now" for policy rules. The fixture data needs its own day; see RELAYOPS_DEMO_NOW."""
    return settings.demo_now or datetime.now(UTC)


@contextmanager
def single_process(app_engine: Engine) -> Iterator[None]:
    with app_engine.connect() as conn:
        if not conn.execute(select(func.pg_try_advisory_lock(SINGLE_PROCESS_LOCK))).scalar_one():
            raise AlreadyRunning("another API process is already using this database")
        conn.commit()  # the lock belongs to the session, not to this transaction
        yield


def build_agent(
    settings: Settings,
    app_engine: Engine,
    readonly_engine: Engine,
    saver: ThreadedPostgresSaver,
    classifier: IntentClassifier | None,
) -> AgentService | None:
    llm_settings = load_llm_settings()
    llm = choose_model(llm_settings)
    if llm is None:
        return None
    return AgentService(
        app=app_engine,
        server=server_parameters(settings, str(load_ml_settings().hf_home)),
        checkpointer=saver,
        llm=llm,
        prices=prices_from(llm_settings),
        classify=classifier.predict if classifier else None,
        retrieve=build_retriever(readonly_engine, load_rag_config()).retrieve,
        clock=lambda: clock(settings),
    )


def build_app() -> FastAPI:
    """Wire settings and one engine per role into the app; nothing is built at import time."""
    settings = load_settings()
    setup_logging(settings.log_level)
    passwords = passwords_from(settings)

    def url(role: str) -> str:
        return role_url(settings.owner_database_url.get_secret_value(), role, passwords[role])

    engine, readonly, approver = (
        create_engine_for(url(role)) for role in ("relay_app", "relay_readonly", "relay_approver")
    )
    classifier = load_intent_classifier(load_ml_settings())
    pool, saver = checkpoint_pool(url("relay_app"))
    agent = build_agent(settings, engine, readonly, saver, classifier)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            with single_process(engine), pool:
                async with anyio.create_task_group() as background:
                    if agent is not None:
                        with engine.connect() as conn:
                            check_policies_current(conn)
                        agent.stop_orphans()
                        agent.expire_overdue()
                        background.start_soon(agent.resume_ready)
                    yield
                    background.cancel_scope.cancel()
        finally:
            for each in (engine, readonly, approver):
                each.dispose()

    app = create_app(
        lambda: ping(engine),
        classifier,
        case_routes(engine, approver, agent),
        proposal_routes(engine),
        console_routes(
            engine,
            lambda: clock(settings),
            clock_fixed=settings.demo_now is not None,
            model_id=agent.llm.model_id if agent else None,
            classifier_loaded=classifier is not None,
        ),
        operations_routes(engine),
        evaluation_routes(),
    )
    app.router.lifespan_context = lifespan
    return app
