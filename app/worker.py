"""
AgentForge — Worker Entry Point (P10-1)

Runs agent jobs in a separate process so the API stays stateless
(CLAUDE.md: "Agent execution may be distributed across worker
nodes"). Phase 10 reuses the proven in-process executor path:

- The API writes the AgentLog row with status='running' BEFORE
  scheduling execution (see app/routers/agents.py run_agent).
- The worker polls AgentLog rows that are stuck in 'running' past
  a grace period (crashed scheduler, restart) and re-drives them
  through AgentExecutor, updating status afterwards.

Hard rules kept:
- AgentLog row is written before execution; final status is always
  committed, even on failure.
- PHI masking happens inside the executor path (services.phi_masking)
  — the worker never logs raw input.
- DB access only via SQLAlchemy sessions; no CrewAI import here.

Env:
- DATABASE_URL          (Settings)
- WORKER_POLL_INTERVAL  seconds between polls (default 5)
- WORKER_GRACE_SECONDS  'running' rows older than this are retried
                        (default: RUN_TIMEOUT_SECONDS + 60)
"""

import logging
import os
import time

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .config import settings
from .logging_config import setup_logging
from .main import register_builtin_skills, seed_builtin_templates
from .models.agent_log import AgentLog

logger = logging.getLogger("agentforge.worker")


def poll_interval() -> float:
    """Seconds to wait between queue polls (env WORKER_POLL_INTERVAL)."""
    return float(os.environ.get("WORKER_POLL_INTERVAL", "5"))


def grace_seconds() -> int:
    """A 'running' row older than this is considered orphaned and retried."""
    default = settings.RUN_TIMEOUT_SECONDS + 60
    return int(os.environ.get("WORKER_GRACE_SECONDS", str(default)))


def recover_orphaned_runs(db) -> int:
    """Re-drive AgentLog rows stuck in 'running' past the grace period.

    Returns the number of rows recovered. Each recovered run is executed
    through the same code path the API background task uses
    (app.routers.agents._execute_agent), so status transitions, timeouts
    and failure recording are identical.
    """
    from datetime import datetime, timedelta, timezone

    from .routers.agents import _execute_agent

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=grace_seconds())
    stuck = (
        db.query(AgentLog)
        .filter(AgentLog.status == "running", AgentLog.timestamp < cutoff)
        .all()
    )
    recovered = 0
    for log_entry in stuck:
        logger.warning(
            "Recovering orphaned run %s for agent %s", log_entry.id, log_entry.agent_id
        )
        # _execute_agent re-reads the row and owns its own session; the
        # status is only overwritten on success/timeout/failure paths.
        _execute_agent(
            agent_id=log_entry.agent_id,
            run_id=log_entry.id,
            input_text=log_entry.input or "",
            db_url=str(settings.DATABASE_URL),
        )
        recovered += 1
    return recovered


def run_worker_once() -> int:
    """One poll cycle: recover orphaned runs. Returns rows recovered."""
    connect_args = {}
    db_url = str(settings.DATABASE_URL)
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(db_url, connect_args=connect_args)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = Session()
    try:
        return recover_orphaned_runs(db)
    finally:
        db.close()
        engine.dispose()


def main() -> None:
    """Worker main loop: seed registries, then poll forever."""
    setup_logging()
    seed_builtin_templates()
    register_builtin_skills()
    logger.info(
        "AgentForge worker started (poll=%ss, grace=%ss)",
        poll_interval(),
        grace_seconds(),
    )
    while True:
        try:
            recovered = run_worker_once()
            if recovered:
                logger.info("Recovered %s orphaned run(s)", recovered)
        except Exception:
            # A bad cycle must never kill the worker; the next poll retries.
            logger.exception("Worker poll cycle failed")
        time.sleep(poll_interval())


if __name__ == "__main__":
    main()