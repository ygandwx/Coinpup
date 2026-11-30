"""Append-only notifications; financial facts remain in the existing ledger tables."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from coinpup_api.models import Base


class ChangeLog(Base):
    __tablename__ = "change_log"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_change_log_ledger_owner",
            ondelete="RESTRICT",
        ),
        CheckConstraint("seq > 0", name="ck_change_log_seq"),
        CheckConstraint("entity_version > 0", name="ck_change_log_entity_version"),
        CheckConstraint("btrim(entity_id) <> ''", name="ck_change_log_entity_id"),
        CheckConstraint(
            "entity_type IN ('entities', 'ledgers', 'accounts', 'account_assets', "
            "'categories', 'assets', 'financial_operations', 'stored_files', "
            "'operation_file_links', 'ocr_jobs', 'ocr_drafts', 'ocr_confirmations', "
            "'business_parties', 'business_documents', 'business_document_lines', "
            "'ledger_periods', 'ledger_period_audits', 'ledger_period_receipts', "
            "'business_projects', 'recurring_invoice_rules', 'recurring_invoice_instances', "
            "'reminder_events', 'reminder_event_revisions', "
            "'reminder_delivery_configs', 'reminder_delivery_revisions', "
            "'business_confirmations', 'business_postings', 'business_payments', "
            "'business_allocations', 'business_allocation_lines', "
            "'business_allocation_returns', 'business_allocation_return_lines', "
            "'business_refunds', 'business_refund_returns', "
            "'business_credits', 'business_credit_lines', 'business_credit_revisions', "
            "'business_credit_revision_members', 'business_refund_revisions', "
            "'business_refund_revision_returns', 'business_return_revisions', "
            "'business_return_revision_members', 'business_document_revisions', "
            "'business_document_revision_lines', 'business_document_accruals', "
            "'business_invoice_profiles', 'business_invoice_reservations', "
            "'business_invoice_completions', 'interledger_settings', 'interledger_groups', "
            "'manual_prices', 'reminder_email_deliveries', 'reminder_email_evidence', "
            "'quote_observations', 'reminder_inbox_deliveries', 'platform_transfers', "
            "'websites', 'website_accounts', 'website_bindings', 'payment_tool_changes', "
            "'expense_plans', 'expense_drafts', 'website_expense_records')",
            name="ck_change_log_entity_type",
        ),
        CheckConstraint(
            "change_kind IN ('upsert', 'archive', 'restore', 'cancel')",
            name="ck_change_log_change_kind",
        ),
        Index(
            "ix_change_log_return_slot_birth",
            "ledger_id",
            "entity_type",
            "entity_id",
            postgresql_include=["seq"],
            postgresql_where=text(
                "entity_version=1 AND entity_type IN "
                "('business_allocation_return_lines','business_return_revision_members')"
            ),
        ),
        Index("ix_change_log_owner_seq", "owner_id", "seq"),
    )

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("administrators.id", name="fk_change_log_owner", ondelete="RESTRICT"),
        nullable=False,
    )
    ledger_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    entity_version: Mapped[int] = mapped_column(Integer, nullable=False)
    change_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )
