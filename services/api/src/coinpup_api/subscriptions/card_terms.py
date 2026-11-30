"""Validate and freeze the unit of a monetary card term inside encrypted account details."""

from datetime import date

from coinpup_api.ledger.common import asset_definition
from coinpup_api.ledger.errors import MoneyError
from coinpup_api.ledger.money import Amount
from coinpup_api.ledger.service import LedgerError
from coinpup_api.reminders.mail_attempt import single_mailbox


def validate_terms(service, session, kind, details, previous, base_asset):
    if kind in ("credit_card", "debit_card") and details.get("card_reminder_locale") not in (
        None,
        "",
        "en",
        "zh",
    ):
        raise LedgerError("card_notice_locale", 422, "Choose a supported reminder language.")
    if kind in ("credit_card", "debit_card") and details.get("card_reminder_email"):
        try:
            single_mailbox(details["card_reminder_email"])
        except ValueError:
            raise LedgerError(
                "card_notice_email", 422, "Enter one valid reminder recipient."
            ) from None
    if kind != "credit_card":
        return
    fee = details.get("annual_fee_amount")
    fee_date = details.get("annual_fee_date")
    if any((fee, fee_date, details.get("annual_fee_asset_id"))):
        try:
            if not fee or not fee_date or date.fromisoformat(fee_date).isoformat() != fee_date:
                raise ValueError
        except ValueError:
            raise LedgerError(
                "card_annual_fee", 422, "Enter the annual fee and calendar date together."
            ) from None
    for key, unit in (
        ("credit_limit", "credit_limit_asset_id"),
        ("annual_fee_amount", "annual_fee_asset_id"),
    ):
        if not details.get(key):
            continue
        details[unit] = details.get(unit) or previous.get(unit) or base_asset
        if details[key] == previous.get(key) and details[unit] == previous.get(unit):
            continue
        asset = service._assets(session, {details[unit]})[0]
        if key == "credit_limit":
            # Legacy contractual thresholds are exact decimal text with up to 18 places.
            # They never participate in a posting; retain that contract and pin the unit.
            continue
        try:
            amount = Amount.parse(details[key], asset_definition(asset))
        except MoneyError as error:
            raise LedgerError(
                error.code, 422, "Check the card term amount and currency precision."
            ) from None
        if amount.minor_units < 0:
            raise LedgerError("card_term_amount", 422, "Card amounts must be nonnegative.")
