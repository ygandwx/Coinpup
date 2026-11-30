"""The merchant's original price and the bank's actual charge are independent evidence."""

from uuid import UUID

from coinpup_api.ledger.posting_schemas import CalendarDateFilter, QuantityText
from coinpup_api.ledger.schemas import AssetId, Command, Version


class WebsiteExpenseCreate(Command):
    id: UUID
    website_account_id: UUID | None = None
    payer_ledger_id: UUID
    beneficiary_ledger_id: UUID
    payment_tool_id: UUID
    category_id: UUID
    transaction_date: CalendarDateFilter
    original_asset_id: AssetId
    original_amount: QuantityText
    booked_asset_id: AssetId
    booked_amount: QuantityText
    fee_amount: QuantityText = "0"
    expected_version: Version | None = None


class WebsiteExpenseReceipt(WebsiteExpenseCreate):
    ledger_id: UUID
    website_id: UUID | None
    draft_id: UUID | None
    operation_id: UUID
    advance_id: UUID | None
    fee_operation_id: UUID | None
    fee_advance_id: UUID | None
