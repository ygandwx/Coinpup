"""Frozen links between reviewed merchant evidence and the operations it posted."""

from datetime import date
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from coinpup_api.models import Base


class WebsiteExpenseRecord(Base):
    __tablename__ = "website_expense_records"
    __table_args__ = (
        UniqueConstraint("ledger_id", "command_key", name="uq_web_expense_key"),
        UniqueConstraint("draft_id", name="uq_web_expense_draft"),
        UniqueConstraint("operation_id", name="uq_web_expense_operation"),
        ForeignKeyConstraint(
            ["ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_web_expense_owner",
        ),
        ForeignKeyConstraint(
            ["payer_ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_web_expense_payer",
        ),
        ForeignKeyConstraint(
            ["beneficiary_ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_web_expense_beneficiary",
        ),
        ForeignKeyConstraint(
            ["website_id", "ledger_id"],
            ["websites.id", "websites.ledger_id"],
            name="fk_web_expense_site",
        ),
        ForeignKeyConstraint(
            ["website_account_id", "ledger_id"],
            ["website_accounts.id", "website_accounts.ledger_id"],
            name="fk_web_expense_site_account",
        ),
        ForeignKeyConstraint(
            ["draft_id", "ledger_id"],
            ["expense_drafts.id", "expense_drafts.ledger_id"],
            name="fk_web_expense_draft",
        ),
        ForeignKeyConstraint(
            ["payment_tool_id", "payer_ledger_id"],
            ["accounts.id", "accounts.ledger_id"],
            name="fk_web_expense_tool",
        ),
        ForeignKeyConstraint(
            ["operation_id", "beneficiary_ledger_id"],
            ["financial_operations.id", "financial_operations.ledger_id"],
            name="fk_web_expense_operation",
        ),
        ForeignKeyConstraint(
            ["fee_operation_id", "beneficiary_ledger_id"],
            ["financial_operations.id", "financial_operations.ledger_id"],
            name="fk_web_expense_fee_operation",
        ),
        CheckConstraint(
            "website_account_id IS NOT NULL OR draft_id IS NOT NULL", name="ck_web_expense_source"
        ),
        CheckConstraint(
            "(website_account_id IS NULL) = (website_id IS NULL)", name="ck_web_expense_site"
        ),
        CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$' AND jsonb_typeof(receipt) = 'object'",
            name="ck_web_expense_receipt",
        ),
        Index("ix_web_expense_history", "ledger_id", "transaction_date", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(Uuid)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    payer_ledger_id: Mapped[UUID] = mapped_column(Uuid)
    beneficiary_ledger_id: Mapped[UUID] = mapped_column(Uuid)
    website_id: Mapped[UUID | None] = mapped_column(Uuid)
    website_account_id: Mapped[UUID | None] = mapped_column(Uuid)
    draft_id: Mapped[UUID | None] = mapped_column(Uuid)
    payment_tool_id: Mapped[UUID] = mapped_column(Uuid)
    operation_id: Mapped[UUID] = mapped_column(Uuid)
    fee_operation_id: Mapped[UUID | None] = mapped_column(Uuid)
    transaction_date: Mapped[date] = mapped_column(Date)
    command_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    receipt: Mapped[dict] = mapped_column(JSONB)
