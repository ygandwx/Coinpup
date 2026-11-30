"""Authenticated application with independent ledgers and atomic financial posting."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from coinpup_api import __version__
from coinpup_api.auth import create_auth_router
from coinpup_api.business.allocation_return_router import create_allocation_return_router
from coinpup_api.business.confirmation_router import create_business_confirmation_router
from coinpup_api.business.credit_router import create_credit_router
from coinpup_api.business.draft_router import create_business_draft_router
from coinpup_api.business.invoice_issuance_router import create_invoice_issuance_router
from coinpup_api.business.invoice_profile_router import create_invoice_profile_router
from coinpup_api.business.recurring_router import create_recurring_router
from coinpup_api.business.refund_router import create_refund_router
from coinpup_api.business.router import create_business_router
from coinpup_api.business.settlement_router import create_business_settlement_router
from coinpup_api.config import Settings
from coinpup_api.database import Database, DatabaseProbe
from coinpup_api.files.router import create_document_router
from coinpup_api.ledger.control_router import create_control_router
from coinpup_api.ledger.period_router import create_period_router
from coinpup_api.ledger.platform_transfer_router import create_platform_transfer_router
from coinpup_api.ledger.posting_router import create_posting_router
from coinpup_api.ledger.router import create_ledger_router
from coinpup_api.ocr.confirmation_router import create_confirmation_router
from coinpup_api.ocr.draft_reads import create_draft_router
from coinpup_api.ocr.review_router import create_review_router
from coinpup_api.ocr.router import create_ocr_router
from coinpup_api.private_fields import PrivateFieldError, verify_database_key
from coinpup_api.reminders.router import create_reminder_router
from coinpup_api.reporting.router import create_reporting_router
from coinpup_api.settlement.router import create_interledger_router
from coinpup_api.spending.router import create_spending_router
from coinpup_api.subscriptions.router import create_expense_plan_router
from coinpup_api.sync.ack_router import create_ack_router
from coinpup_api.sync.device_router import create_device_router
from coinpup_api.sync.financial_sync_router import create_financial_sync_router
from coinpup_api.sync.router import create_sync_router
from coinpup_api.websites.router import create_website_router

logger = logging.getLogger("coinpup")


class Health(BaseModel):
    service: Literal["coinpup-api"] = "coinpup-api"
    status: Literal["ok", "unavailable"] = "ok"


def create_app(
    settings: Settings | None = None,
    database: DatabaseProbe | None = None,
    web_dist: Path | None = None,
    *,
    ocr_configuration: dict | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if settings.ocr_enabled and ocr_configuration is None:
        from coinpup_api.ocr.runtime import processing_configuration

        ocr_configuration = {
            "lease_seconds": 120,
            "retry_seconds": 30,
            "processing": processing_configuration(),
        }
    probe = database if database is not None else Database(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("Coinpup API starting")
        try:
            if (engine := getattr(probe, "engine", None)) is not None:
                verify_database_key(engine)
            yield
        finally:
            probe.close()
            logger.info("Coinpup API stopped")

    production = settings.environment == "production"
    app = FastAPI(
        title="Coinpup API",
        version=__version__,
        description="Coinpup session, ledger structure and exact financial operations API.",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path != "/docs":  # Development-only Swagger uses its own scripts.
            response.headers.setdefault(
                "Content-Security-Policy",
                (
                    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
                ),
            )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        if production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        # FastAPI normally returns rejected input, which may contain credentials.
        account_write = getattr(request.scope.get("route"), "name", None) in {
            "create_account",
            "update_account",
            "create_website",
            "edit_website",
            "create_website_account",
            "edit_website_account",
            "change_payment_tool",
        }
        details = []
        for item in error.errors():
            location = item["loc"]
            if account_write:
                # Metadata keys are user input too. Do not echo an invalid secret
                # entered as a dict key or as an unknown top-level field.
                if location[:2] == ("body", "details"):
                    location = location[:2]
                elif item["type"] == "extra_forbidden":
                    location = location[:1]
            details.append({"loc": location, "type": item["type"], "msg": "Invalid value"})
        return JSONResponse(status_code=422, content={"detail": details})

    @app.exception_handler(PrivateFieldError)
    async def private_field_error(request: Request, error: PrivateFieldError):
        logger.warning("Private account storage unavailable")
        return JSONResponse(status_code=503, content={"detail": "Service unavailable"})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError):
        logger.warning("Database operation unavailable")
        return JSONResponse(status_code=503, content={"detail": "Service unavailable"})

    app.include_router(create_auth_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_ledger_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_business_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_invoice_profile_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_invoice_issuance_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_business_draft_router(settings, getattr(probe, "engine", None)))
    app.include_router(
        create_business_confirmation_router(settings, getattr(probe, "engine", None))
    )
    app.include_router(create_recurring_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_business_settlement_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_allocation_return_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_refund_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_credit_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_reminder_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_reporting_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_posting_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_period_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_control_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_spending_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_expense_plan_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_website_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_interledger_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_platform_transfer_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_document_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_sync_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_device_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_ack_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_financial_sync_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_draft_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_review_router(settings, getattr(probe, "engine", None)))
    app.include_router(create_confirmation_router(settings, getattr(probe, "engine", None)))
    app.include_router(
        create_ocr_router(settings, getattr(probe, "engine", None), ocr_configuration)
    )

    @app.get("/api/v1/health/live", response_model=Health, tags=["health"])
    def liveness() -> Health:
        """Process health. Does not require a database connection."""
        return Health()

    @app.get(
        "/api/v1/health/ready",
        response_model=Health,
        responses={503: {"model": Health, "description": "Database unavailable"}},
        tags=["health"],
    )
    def readiness() -> Health | JSONResponse:
        """Check connectivity, not migration state or completed product capabilities."""
        try:
            probe.check()
        except SQLAlchemyError:
            # Never include exception text: drivers can expose connection information.
            logger.warning("Database readiness check failed")
            return JSONResponse(status_code=503, content=Health(status="unavailable").model_dump())
        return Health()

    distribution = web_dist or Path(__file__).resolve().parents[4] / "apps/web/dist"
    if (distribution / "index.html").is_file():
        if (distribution / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=distribution / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        @app.get("/login", include_in_schema=False)
        def web_index():
            return FileResponse(distribution / "index.html", headers={"Cache-Control": "no-cache"})

        if (distribution / "coinpup.svg").is_file():

            @app.get("/coinpup.svg", include_in_schema=False)
            def web_brand():
                return FileResponse(distribution / "coinpup.svg", media_type="image/svg+xml")

    return app
