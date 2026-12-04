import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    audit_logs,
    auth,
    copilot,
    datasets,
    decisions,
    demo,
    entities,
    evidence,
    interventions,
    plans,
    health,
    jobs,
    organizations,
    processes,
    reconciliation,
    reports,
)
from app.core.config import get_settings
from app.core.errors import install_error_handlers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=s.app_name,
        version=s.app_version,
        description=(
            "NexusIQ — evidence-aware, causally informed and execution-robust business decision orchestration "
            "for SME retail/wholesale P2P and O2C operations. Organization-scoped routes require "
            "`Authorization: Bearer <token>` and `X-Org-Id`."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "X-Org-Id", "X-Trace-Id"],
        expose_headers=["X-Trace-Id"],
    )
    install_error_handlers(app)

    app.include_router(health.router)
    api_prefix = "/api/v1"
    app.include_router(auth.router, prefix=api_prefix)
    app.include_router(organizations.router, prefix=api_prefix)
    app.include_router(audit_logs.router, prefix=api_prefix)
    app.include_router(datasets.router, prefix=api_prefix)
    app.include_router(jobs.router, prefix=api_prefix)
    app.include_router(entities.router, prefix=api_prefix)
    app.include_router(demo.router, prefix=api_prefix)
    app.include_router(reconciliation.router, prefix=api_prefix)
    app.include_router(processes.router, prefix=api_prefix)
    app.include_router(evidence.router, prefix=api_prefix)
    app.include_router(interventions.router, prefix=api_prefix)
    app.include_router(plans.router, prefix=api_prefix)
    app.include_router(decisions.router, prefix=api_prefix)
    app.include_router(reports.router, prefix=api_prefix)
    app.include_router(copilot.router, prefix=api_prefix)
    return app


app = create_app()
