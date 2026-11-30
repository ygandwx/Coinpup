"""Browser-authenticated review, posting and merchant history."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from coinpup_api.access import BrowserAccess
from coinpup_api.auth import Identity
from coinpup_api.ledger.posting_router import raw_command_body
from coinpup_api.ledger.service import LedgerError
from coinpup_api.spending.schemas import WebsiteExpenseCreate, WebsiteExpenseReceipt
from coinpup_api.spending.service import WebsiteExpenses


def create_spending_router(settings, engine):
    router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}", tags=["website expenses"])
    access, service = BrowserAccess(settings, engine), WebsiteExpenses(engine)
    reader = Annotated[Identity, Depends(access.read)]
    writer = Annotated[Identity, Depends(access.write)]
    original = Annotated[bytes, Depends(raw_command_body)]
    key = Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]{1,128}$"),
    ]

    def run(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except LedgerError as error:
            raise HTTPException(error.status, {"code": error.code, "message": str(error)}) from None

    @router.post("/website-expenses", response_model=WebsiteExpenseReceipt, status_code=201)
    def create_website_expense(
        ledger_id: UUID,
        body: WebsiteExpenseCreate,
        identity: writer,
        idempotency_key: key,
        raw_body: original,
    ):
        return run(service.post, identity.id, ledger_id, body, idempotency_key, raw_body=raw_body)

    @router.post(
        "/expense-drafts/{draft_id}/confirm", response_model=WebsiteExpenseReceipt, status_code=201
    )
    def confirm_expense_draft(
        ledger_id: UUID,
        draft_id: UUID,
        body: WebsiteExpenseCreate,
        identity: writer,
        idempotency_key: key,
        raw_body: original,
    ):
        return run(
            service.post,
            identity.id,
            ledger_id,
            body,
            idempotency_key,
            draft_id=draft_id,
            raw_body=raw_body,
        )

    @router.get("/website-expenses", response_model=list[WebsiteExpenseReceipt])
    def website_expense_history(
        ledger_id: UUID,
        identity: reader,
        website_id: UUID | None = None,
        website_account_id: UUID | None = None,
        payment_tool_id: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        return run(
            service.history,
            identity.id,
            ledger_id,
            website_id=website_id,
            website_account_id=website_account_id,
            payment_tool_id=payment_tool_id,
            limit=limit,
            offset=offset,
        )

    return router
