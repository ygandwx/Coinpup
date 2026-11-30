"""Lifecycle events and the last valid UTC day of the card's recorded expiry month."""

import re
from calendar import monthrange
from datetime import UTC, date, datetime

from sqlalchemy import select

from coinpup_api.ledger.account_private_data import read_details
from coinpup_api.ledger.models import Account
from coinpup_api.ledger.service import LedgerError
from coinpup_api.websites.models import PaymentToolChange


def card_expiry(kind, details):
    if kind not in {"credit_card", "debit_card"}:
        return None
    dates = []
    for key, value in details.items():
        normalized = "".join(character for character in key.casefold() if character.isalnum())
        if normalized not in {"expiry", "cardexpiry", "cardexpirydate", "expirationdate"}:
            continue
        if re.fullmatch(r"(0[1-9]|1[0-2])/[0-9]{2}", value):
            month, year = int(value[:2]), 2000 + int(value[3:])
            dates.append(date(year, month, monthrange(year, month)[1]))
    return min(dates, default=None)


def expires_on(account):
    return (
        card_expiry(account.kind, read_details(account))
        if account.kind in {"credit_card", "debit_card"}
        else None
    )


def effective_tool_status(explicit, expiry, as_of):
    return "expired" if explicit == "active" and expiry is not None and as_of > expiry else explicit


def latest_state_query(ledger, tool):
    return (
        select(PaymentToolChange.status)
        .where(PaymentToolChange.ledger_id == ledger, PaymentToolChange.payment_tool_id == tool)
        .order_by(PaymentToolChange.version.desc())
        .limit(1)
    )


def latest_tool_state(session, ledger, tool):
    return session.scalar(latest_state_query(ledger, tool)) or "active"


def require_active_tool(session, ledger, tool, transaction_date=None, *, account=None):
    if latest_tool_state(session, ledger, tool) != "active":
        raise LedgerError("payment_tool_inactive", 409, "Choose an active payment tool.")
    if account is None:
        account = session.scalar(
            select(Account).where(
                Account.id == tool,
                Account.ledger_id == ledger,
                Account.kind.in_(("credit_card", "debit_card")),
            )
        )
    today = datetime.now(UTC).date()
    if (
        account is not None
        and effective_tool_status(
            "active", expires_on(account), max(today, transaction_date or today)
        )
        == "expired"
    ):
        raise LedgerError("payment_tool_inactive", 409, "Choose a card valid on the charge date.")
