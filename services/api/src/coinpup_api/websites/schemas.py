"""The public directory API. Private search terms stay out of request URLs."""

from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from coinpup_api.ledger.schemas import Command

WebsiteStatus = Literal["active", "suspended", "archived"]
ToolStatus = Literal["active", "frozen", "lost", "disabled", "closed", "expired"]
Version = Annotated[int, Field(strict=True, ge=1)]
Name = Annotated[str, Field(min_length=1, max_length=160)]
Note = Annotated[str, Field(max_length=1000)]
Identifier = Annotated[str, Field(min_length=1, max_length=254)]


class WebsiteFields(Command):
    name: Name
    url: str = Field(default="", max_length=2048)
    note: Note = ""
    archived: bool = False

    @field_validator("url")
    @classmethod
    def web_url(cls, value):
        if value:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"https", "http"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or any(ord(c) < 33 for c in value)
                or "\\" in value
            ):
                raise ValueError("Choose an HTTP(S) website URL without credentials")
        return value


class WebsiteCreate(WebsiteFields):
    id: UUID | None = None


class WebsiteEdit(WebsiteFields):
    expected_version: Version


class WebsiteView(WebsiteFields):
    id: UUID
    ledger_id: UUID
    version: int


class WebsiteAccountFields(Command):
    website_id: UUID
    identifier: Identifier
    status: WebsiteStatus = "active"
    note: Note = ""

    @field_validator("identifier")
    @classmethod
    def identifier_not_empty(cls, value):
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("A non-empty identifier is required")
        return value


class WebsiteAccountCreate(WebsiteAccountFields):
    id: UUID | None = None


class WebsiteAccountEdit(WebsiteAccountFields):
    expected_version: Version


class WebsiteBindingView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    ledger_id: UUID
    website_account_id: UUID
    payer_ledger_id: UUID
    payment_tool_id: UUID
    starts_at: datetime
    ends_at: datetime | None


class WebsiteAccountView(WebsiteAccountFields):
    id: UUID
    ledger_id: UUID
    version: int
    current_binding: WebsiteBindingView | None


class WebsiteBindingChange(Command):
    expected_version: Version
    payer_ledger_id: UUID | None = None
    payment_tool_id: UUID | None = None

    @model_validator(mode="after")
    def complete_pair(self):
        if (self.payer_ledger_id is None) != (self.payment_tool_id is None):
            raise ValueError("Select both the payment tool and its ledger")
        return self


class WebsiteDeleted(BaseModel):
    id: UUID


class AffectedBinding(BaseModel):
    id: UUID
    ledger_id: UUID
    website_account_id: UUID


class AffectedSubscription(BaseModel):
    overdue_drafts: int
    id: UUID
    ledger_id: UUID
    title: str
    status: str
    version: int


class AffectedDraft(BaseModel):
    id: UUID
    ledger_id: UUID
    title: str
    version: int


class PaymentToolChangeView(BaseModel):
    id: UUID
    status: ToolStatus
    changed_at: datetime
    reason: str
    replacement_tool_id: UUID | None


class PaymentToolSummary(BaseModel):
    ledger_id: UUID
    payment_tool_id: UUID
    status: ToolStatus


class PaymentToolImpact(BaseModel):
    expires_on: date | None
    naturally_expired: bool
    ledger_id: UUID
    payment_tool_id: UUID
    status: ToolStatus
    bindings: list[AffectedBinding]
    active_subscriptions: list[AffectedSubscription]
    preserved_subscriptions: list[AffectedSubscription]
    pending_drafts: list[AffectedDraft]
    preview_token: str
    history: list[PaymentToolChangeView]


class PaymentToolLifecycle(Command):
    status: ToolStatus
    reason: str = Field(min_length=1, max_length=500)
    replacement_tool_id: UUID | None = None
    preview_token: str = Field(pattern="^[a-f0-9]{64}$")

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, value):
        if not value.strip():
            raise ValueError("A reason is required")
        return value.strip()
