"""Private website profiles and the dated, owner-checked links to payment accounts."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from coinpup_api.models import Base

ENVELOPE = "^v1[.][A-Za-z0-9_-]{1,32}[.][A-Za-z0-9+/]{38,}={0,2}$"


class Website(Base):
    __tablename__ = "websites"
    __table_args__ = (
        UniqueConstraint("id", "ledger_id", name="uq_websites_ledger"),
        CheckConstraint("version > 0 AND btrim(name) <> ''", name="ck_websites_version_name"),
        CheckConstraint(f"profile_ciphertext ~ '{ENVELOPE}'", name="ck_websites_envelope"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(ForeignKey("ledgers.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(160))
    profile_ciphertext: Mapped[str] = mapped_column(Text)
    archived: Mapped[bool] = mapped_column(Boolean)
    version: Mapped[int] = mapped_column(Integer)


class WebsiteAccount(Base):
    __tablename__ = "website_accounts"
    __table_args__ = (
        UniqueConstraint("id", "ledger_id", name="uq_website_accounts_ledger"),
        ForeignKeyConstraint(
            ["website_id", "ledger_id"],
            ["websites.id", "websites.ledger_id"],
            name="fk_website_accounts_site",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('active','suspended','archived') AND version > 0",
            name="ck_website_accounts_status_version",
        ),
        CheckConstraint(f"profile_ciphertext ~ '{ENVELOPE}'", name="ck_website_accounts_envelope"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    website_id: Mapped[UUID] = mapped_column(Uuid)
    profile_ciphertext: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10))
    version: Mapped[int] = mapped_column(Integer)


class WebsiteBinding(Base):
    __tablename__ = "website_bindings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["website_account_id", "ledger_id"],
            ["website_accounts.id", "website_accounts.ledger_id"],
            name="fk_website_bindings_website_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["payment_tool_id", "payer_ledger_id"],
            ["accounts.id", "accounts.ledger_id"],
            name="fk_website_bindings_payment_tool",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_website_bindings_beneficiary",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["payer_ledger_id", "owner_id"],
            ["ledgers.id", "ledgers.owner_id"],
            name="fk_website_bindings_payer",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "ends_at IS NULL OR ends_at >= starts_at", name="ck_website_bindings_dates"
        ),
        Index(
            "uq_website_bindings_current",
            "website_account_id",
            unique=True,
            postgresql_where=text("ends_at IS NULL"),
        ),
        Index("ix_website_bindings_tool", "payment_tool_id", "payer_ledger_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(Uuid)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    website_account_id: Mapped[UUID] = mapped_column(Uuid)
    payer_ledger_id: Mapped[UUID] = mapped_column(Uuid)
    payment_tool_id: Mapped[UUID] = mapped_column(Uuid)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaymentToolChange(Base):
    __tablename__ = "payment_tool_changes"
    __table_args__ = (
        UniqueConstraint("payment_tool_id", "version", name="uq_payment_tool_changes_version"),
        ForeignKeyConstraint(
            ["payment_tool_id", "ledger_id"],
            ["accounts.id", "accounts.ledger_id"],
            name="fk_payment_tool_changes_tool",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["replacement_tool_id", "ledger_id"],
            ["accounts.id", "accounts.ledger_id"],
            name="fk_payment_tool_changes_replacement",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('active','frozen','lost','disabled','closed','expired') AND version > 0",
            name="ck_payment_tool_changes_status_version",
        ),
        CheckConstraint(
            "replacement_tool_id IS NULL OR replacement_tool_id <> payment_tool_id",
            name="ck_payment_tool_changes_distinct",
        ),
        CheckConstraint(
            f"reason_ciphertext ~ '{ENVELOPE}'", name="ck_payment_tool_changes_envelope"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ledger_id: Mapped[UUID] = mapped_column(Uuid)
    payment_tool_id: Mapped[UUID] = mapped_column(Uuid)
    replacement_tool_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(10))
    reason_ciphertext: Mapped[str] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer)
