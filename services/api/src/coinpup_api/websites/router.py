"""Authenticated, owner-scoped profiles and payment-tool impact review."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from coinpup_api.access import BrowserAccess
from coinpup_api.auth import Identity
from coinpup_api.ledger.service import LedgerError
from coinpup_api.websites.lifecycle import PaymentToolService
from coinpup_api.websites.models import Website, WebsiteAccount
from coinpup_api.websites.schemas import (
    PaymentToolImpact,
    PaymentToolLifecycle,
    PaymentToolSummary,
    WebsiteAccountCreate,
    WebsiteAccountEdit,
    WebsiteAccountView,
    WebsiteBindingChange,
    WebsiteBindingView,
    WebsiteCreate,
    WebsiteDeleted,
    WebsiteEdit,
    WebsiteView,
)
from coinpup_api.websites.service import WebsiteService


def create_website_router(settings, engine):
    router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}", tags=["website accounts"])
    access, sites, tools = (
        BrowserAccess(settings, engine),
        WebsiteService(engine),
        PaymentToolService(engine),
    )
    reader = Annotated[Identity, Depends(access.read)]
    writer = Annotated[Identity, Depends(access.write)]
    version = Annotated[int, Query(ge=1)]
    size = Annotated[int, Query(ge=1, le=200)]
    start = Annotated[int, Query(ge=0, le=100000)]

    def execute(operation, *args):
        try:
            return operation(*args)
        except LedgerError as error:
            raise HTTPException(error.status, {"code": error.code, "message": str(error)}) from None

    @router.get("/websites", response_model=list[WebsiteView])
    def list_websites(ledger_id: UUID, identity: reader, limit: size = 100, offset: start = 0):
        return execute(sites.websites, identity.id, ledger_id, limit, offset)

    @router.post("/websites", response_model=WebsiteView, status_code=201)
    def create_website(ledger_id: UUID, body: WebsiteCreate, identity: writer):
        return execute(sites.save_website, identity.id, ledger_id, body)

    @router.put("/websites/{website_id}", response_model=WebsiteView)
    def edit_website(ledger_id: UUID, website_id: UUID, body: WebsiteEdit, identity: writer):
        return execute(sites.save_website, identity.id, ledger_id, body, website_id)

    @router.delete("/websites/{website_id}", response_model=WebsiteDeleted)
    def delete_website(
        ledger_id: UUID, website_id: UUID, expected_version: version, identity: writer
    ):
        return execute(sites.delete, identity.id, ledger_id, Website, website_id, expected_version)

    @router.get("/website-accounts", response_model=list[WebsiteAccountView])
    def list_website_accounts(
        ledger_id: UUID, identity: reader, limit: size = 100, offset: start = 0
    ):
        return execute(sites.accounts, identity.id, ledger_id, limit, offset)

    @router.post("/website-accounts", response_model=WebsiteAccountView, status_code=201)
    def create_website_account(ledger_id: UUID, body: WebsiteAccountCreate, identity: writer):
        return execute(sites.save_account, identity.id, ledger_id, body)

    @router.put("/website-accounts/{website_account_id}", response_model=WebsiteAccountView)
    def edit_website_account(
        ledger_id: UUID, website_account_id: UUID, body: WebsiteAccountEdit, identity: writer
    ):
        return execute(sites.save_account, identity.id, ledger_id, body, website_account_id)

    @router.delete("/website-accounts/{website_account_id}", response_model=WebsiteDeleted)
    def delete_website_account(
        ledger_id: UUID, website_account_id: UUID, expected_version: version, identity: writer
    ):
        return execute(
            sites.delete,
            identity.id,
            ledger_id,
            WebsiteAccount,
            website_account_id,
            expected_version,
        )

    @router.get(
        "/website-accounts/{website_account_id}/bindings", response_model=list[WebsiteBindingView]
    )
    def website_binding_history(
        ledger_id: UUID,
        website_account_id: UUID,
        identity: reader,
        limit: size = 100,
        offset: start = 0,
    ):
        return execute(sites.bindings, identity.id, ledger_id, website_account_id, limit, offset)

    @router.post(
        "/website-accounts/{website_account_id}/bindings", response_model=WebsiteAccountView
    )
    def bind_website_account(
        ledger_id: UUID, website_account_id: UUID, body: WebsiteBindingChange, identity: writer
    ):
        return execute(sites.bind, identity.id, ledger_id, website_account_id, body)

    @router.get("/payment-tools", response_model=list[PaymentToolSummary])
    def list_payment_tools(ledger_id: UUID, identity: reader, limit: size = 100, offset: start = 0):
        return execute(tools.summaries, identity.id, ledger_id, limit, offset)

    @router.get("/payment-tools/{payment_tool_id}/impact", response_model=PaymentToolImpact)
    def payment_tool_impact(ledger_id: UUID, payment_tool_id: UUID, identity: reader):
        return execute(tools.preview, identity.id, ledger_id, payment_tool_id)

    @router.post("/payment-tools/{payment_tool_id}/lifecycle", response_model=PaymentToolImpact)
    def change_payment_tool(
        ledger_id: UUID, payment_tool_id: UUID, body: PaymentToolLifecycle, identity: writer
    ):
        return execute(tools.change, identity.id, ledger_id, payment_tool_id, body)

    return router
