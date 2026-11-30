from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from coinpup_api.ledger.posting_schemas import CalendarDateFilter
from coinpup_api.ledger.schemas import AssetId, Command, Name, Version
from coinpup_api.reminders.mail_attempt import single_mailbox

PlanState = Literal["active", "paused", "deferred", "cancelled", "finished"]
DraftState = Literal["pending", "posted", "not_charged"]
ItemType = Literal["server", "domain", "software", "annual_review", "address", "secretary", "other"]
NoticeKind = Literal["subscription", "card_repayment", "card_fee", "card_expiry"]


class ExpensePlanInput(Command):
    title: Name
    item_type: ItemType
    anchor_date: CalendarDateFilter
    interval_months: Annotated[StrictInt, Field(ge=0, le=120)]
    reminder_days: Annotated[
        list[Annotated[StrictInt, Field(ge=0, le=365)]], Field(min_length=1, max_length=366)
    ]
    auto_generate: StrictBool
    website_account_id: UUID | None = None
    payer_ledger_id: UUID | None = None
    payment_tool_id: UUID | None = None
    category_id: UUID | None = None
    original_asset_id: AssetId | None = None
    booked_asset_id: AssetId | None = None
    estimated_amount: Annotated[StrictStr, Field(min_length=1, max_length=40)] | None = None
    email_recipient: Annotated[StrictStr, Field(min_length=1, max_length=320)] | None = None
    locale: Literal["en", "zh"] = "zh"

    @field_validator("email_recipient")
    @classmethod
    def recipient(cls, address):
        return single_mailbox(address) if address else None

    @field_validator("reminder_days")
    @classmethod
    def ordered_leads(cls, days):
        return sorted(set(days), reverse=True)


class ExpensePlanCreate(ExpensePlanInput):
    id: UUID


class ExpensePlanEdit(ExpensePlanInput):
    expected_version: Version


class ExpectedExpenseVersion(Command):
    expected_version: Version


class ExpensePlanTransition(ExpectedExpenseVersion):
    status: Literal["active", "deferred", "paused", "cancelled"]
    defer_until: CalendarDateFilter | None = None

    @model_validator(mode="after")
    def require_date(self):
        if (self.status == "deferred") != (self.defer_until is not None):
            raise ValueError("Only a deferred plan requires a resume date.")
        return self


class ExpenseView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    ledger_id: UUID
    version: int
    title: str
    website_account_id: UUID | None
    payer_ledger_id: UUID
    payment_tool_id: UUID | None
    category_id: UUID | None
    original_asset_id: str | None
    booked_asset_id: str | None
    estimated_amount: str | None

    @field_validator("estimated_amount", mode="before")
    @classmethod
    def unpad_storage(cls, value):
        if not isinstance(value, Decimal):
            return value
        number = format(value, "f")
        return number.rstrip("0").rstrip(".") if "." in number else number


class ExpenseDraftView(ExpenseView):
    plan_id: UUID
    due_date: date
    status: DraftState


class ExpensePlanView(ExpenseView):
    item_type: ItemType
    status: PlanState
    anchor_date: date
    interval_months: int
    next_due_date: date | None = None
    defer_until: date | None
    reminder_days: list[int]
    auto_generate: bool
    locale: Literal["en", "zh"]
    email_recipient: str | None


class UpcomingExpense(BaseModel):
    source_id: UUID
    title: str
    kind: NoticeKind
    due_date: date


class ExpenseAgenda(BaseModel):
    drafts: list[ExpenseDraftView]
    upcoming: list[UpcomingExpense]
