"""Bill schedules and their immutable occurrence snapshots, independent of invoices."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from coinpup_api.models import Base


def _scope(table):
    def ref(name, local, target, remote):
        return ForeignKeyConstraint(
            local,
            [target + "." + col for col in remote],
            name=f"fk_{table}_{name}",
            ondelete="RESTRICT",
        )

    return (
        UniqueConstraint("id", "ledger_id", name=f"uq_{table}_ledger"),
        ref("owner", ["ledger_id", "owner_id"], "ledgers", ["id", "owner_id"]),
        ref("payer", ["payer_ledger_id", "owner_id"], "ledgers", ["id", "owner_id"]),
        ref("tool", ["payment_tool_id", "payer_ledger_id"], "accounts", ["id", "ledger_id"]),
        ref(
            "website", ["website_account_id", "ledger_id"], "website_accounts", ["id", "ledger_id"]
        ),
        ref(
            "category",
            ["category_id", "ledger_id", "category_kind"],
            "categories",
            ["id", "ledger_id", "kind"],
        ),
        ref("original", ["original_asset_id"], "assets", ["asset_id"]),
        ref("booked", ["booked_asset_id"], "assets", ["asset_id"]),
        CheckConstraint("category_kind = 'expense'", name=f"ck_{table}_category"),
        CheckConstraint("version > 0 AND btrim(title) <> ''", name=f"ck_{table}_version"),
        CheckConstraint(
            "estimated_amount IS NULL OR (estimated_amount >= 0 AND original_asset_id IS NOT NULL)",
            name=f"ck_{table}_amount",
        ),
    )


class ExpenseFields:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    owner_id: Mapped[UUID] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    title: Mapped[str] = mapped_column(String(160))
    payer_ledger_id: Mapped[UUID] = mapped_column(Uuid)
    payment_tool_id: Mapped[UUID | None] = mapped_column(Uuid)
    website_account_id: Mapped[UUID | None] = mapped_column(Uuid)
    category_id: Mapped[UUID | None] = mapped_column(Uuid)
    category_kind: Mapped[str] = mapped_column(String(8), server_default="expense")
    estimated_amount: Mapped[Decimal | None] = mapped_column(Numeric(38, 18))
    original_asset_id: Mapped[str | None] = mapped_column(String(200))
    booked_asset_id: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16))


class ExpensePlan(ExpenseFields, Base):
    __tablename__ = "expense_plans"
    __table_args__ = (
        *_scope("expense_plans"),
        CheckConstraint(
            "item_type IN ('server','domain','software','annual_review',"
            "'address','secretary','other')",
            name="ck_expense_plan_type",
        ),
        CheckConstraint(
            "interval_months BETWEEN 0 AND 120 AND next_index >= 0", name="ck_expense_plan_calendar"
        ),
        CheckConstraint(
            "status IN ('active','paused','deferred','cancelled','finished') "
            "AND (status='deferred')=(defer_until IS NOT NULL)",
            name="ck_expense_plan_state",
        ),
        CheckConstraint(
            "cardinality(reminder_days) BETWEEN 1 AND 366 AND 0 <= ALL(reminder_days) "
            "AND 365 >= ALL(reminder_days)",
            name="ck_expense_plan_leads",
        ),
        CheckConstraint("locale IN ('en','zh')", name="ck_expense_plan_locale"),
    )
    item_type: Mapped[str] = mapped_column(String(16))
    anchor_date: Mapped[date] = mapped_column(Date)
    interval_months: Mapped[int] = mapped_column(Integer)
    next_index: Mapped[int] = mapped_column(Integer, server_default="0")
    defer_until: Mapped[date | None] = mapped_column(Date)
    reminder_days: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    auto_generate: Mapped[bool] = mapped_column(Boolean)
    locale: Mapped[str] = mapped_column(String(2))
    email_recipient: Mapped[str | None] = mapped_column(String(320))


class ExpenseDraft(ExpenseFields, Base):
    __tablename__ = "expense_drafts"
    __table_args__ = (
        *_scope("expense_drafts"),
        UniqueConstraint("plan_id", "due_date", name="uq_expense_draft_due"),
        ForeignKeyConstraint(
            ["plan_id", "ledger_id"],
            ["expense_plans.id", "expense_plans.ledger_id"],
            name="fk_expense_draft_plan",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('pending','posted','not_charged')", name="ck_expense_draft_state"
        ),
    )
    plan_id: Mapped[UUID] = mapped_column(Uuid)
    due_date: Mapped[date] = mapped_column(Date)


class CardReminderClock(Base):
    __tablename__ = "expense_card_clocks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "ledger_id"],
            ["accounts.id", "accounts.ledger_id"],
            name="fk_expense_card_clock_tool",
            ondelete="RESTRICT",
        ),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    scanned_through: Mapped[date] = mapped_column(Date)
