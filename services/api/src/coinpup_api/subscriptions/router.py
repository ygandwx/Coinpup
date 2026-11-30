from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from coinpup_api.access import BrowserAccess
from coinpup_api.auth import Identity
from coinpup_api.ledger.service import LedgerError
from coinpup_api.subscriptions.schemas import (
    DraftState,
    ExpectedExpenseVersion,
    ExpenseAgenda,
    ExpenseDraftView,
    ExpensePlanCreate,
    ExpensePlanEdit,
    ExpensePlanTransition,
    ExpensePlanView,
)
from coinpup_api.subscriptions.service import ExpenseService


def create_expense_plan_router(settings, engine):
    router = APIRouter(prefix="/api/v1/ledgers/{ledger_id}", tags=["expense schedules"])
    service, access = ExpenseService(engine), BrowserAccess(settings, engine)
    reader = Annotated[Identity, Depends(access.read)]
    writer = Annotated[Identity, Depends(access.write)]

    def execute(action, *args, **kwargs):
        try:
            return action(*args, **kwargs)
        except LedgerError as error:
            raise HTTPException(error.status, {"code": error.code, "message": str(error)}) from None

    @router.get("/expense-plans", response_model=list[ExpensePlanView])
    def list_expense_plans(
        ledger_id: UUID,
        identity: reader,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        return execute(service.list_plans, identity.id, ledger_id, limit, offset)

    @router.post("/expense-plans", response_model=ExpensePlanView, status_code=201)
    def create_expense_plan(ledger_id: UUID, body: ExpensePlanCreate, identity: writer):
        return execute(service.save, identity.id, ledger_id, body.id, body, create=True)

    @router.put("/expense-plans/{plan_id}", response_model=ExpensePlanView)
    def update_expense_plan(
        ledger_id: UUID, plan_id: UUID, body: ExpensePlanEdit, identity: writer
    ):
        return execute(service.save, identity.id, ledger_id, plan_id, body, create=False)

    @router.post("/expense-plans/{plan_id}/state", response_model=ExpensePlanView)
    def change_expense_plan_state(
        ledger_id: UUID, plan_id: UUID, body: ExpensePlanTransition, identity: writer
    ):
        return execute(service.transition, identity.id, ledger_id, plan_id, body)

    @router.get("/expense-drafts", response_model=list[ExpenseDraftView])
    def list_expense_drafts(
        ledger_id: UUID,
        identity: reader,
        status: DraftState | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        return execute(service.list_drafts, identity.id, ledger_id, status, limit, offset)

    @router.post("/expense-drafts/{draft_id}/not-charged", response_model=ExpenseDraftView)
    def mark_not_charged(
        ledger_id: UUID, draft_id: UUID, body: ExpectedExpenseVersion, identity: writer
    ):
        return execute(service.skip, identity.id, ledger_id, draft_id, body)

    @router.get("/expense-agenda", response_model=ExpenseAgenda)
    def get_expense_agenda(ledger_id: UUID, identity: reader, locale: Literal["en", "zh"] = "zh"):
        return execute(service.agenda, identity.id, ledger_id, locale)

    return router
