"""Post reviewed charges using the existing expense or opt-in interledger command."""

from uuid import uuid4

from sqlalchemy import select

from coinpup_api.ledger.attached import AttachedWrite
from coinpup_api.ledger.common import _invalid_money, asset_definition
from coinpup_api.ledger.errors import MoneyError
from coinpup_api.ledger.idempotency import _IDEMPOTENCY_KEY, _v2_hash
from coinpup_api.ledger.models import CommandReceipt
from coinpup_api.ledger.money import Amount
from coinpup_api.ledger.posting import PostingService
from coinpup_api.ledger.posting_schemas import ExpenseCreate, FeeCreate, PostingSplit
from coinpup_api.ledger.service import LedgerError, LedgerService, _not_found
from coinpup_api.settlement.schemas import InterledgerAdvanceCreate
from coinpup_api.settlement.service import InterledgerService
from coinpup_api.spending.models import WebsiteExpenseRecord
from coinpup_api.spending.schemas import WebsiteExpenseReceipt
from coinpup_api.subscriptions.models import ExpenseDraft
from coinpup_api.websites.models import WebsiteAccount
from coinpup_api.websites.service import active_website_account, require_charge_tool, require_pair


class _ReviewedCharge(AttachedWrite):
    """Carry the tool-and-date authorization into the two existing posting services."""

    def __init__(self, session, owner, body):
        super().__init__(session, owner, body.payer_ledger_id, None)
        self._reviewed = (
            session,
            body.payer_ledger_id,
            body.payment_tool_id,
            body.transaction_date,
        )

    def _require_reviewed(self, session, ledger, tool, day):
        if (session, ledger, tool, day) != self._reviewed:
            raise LedgerError("charge_scope_mismatch", 409, "Review the actual payment tool.")


class _Posting(_ReviewedCharge, PostingService):
    def _check_expense_tool(self, session, ledger_id, payload):
        for tool in {payload.account_id, *(fee.account_id for fee in payload.fees)}:
            self._require_reviewed(session, ledger_id, tool, payload.transaction_date)


class _Advances(_ReviewedCharge, InterledgerService):
    def _check_advance_tool(self, session, ledger_id, payload):
        self._require_reviewed(
            session, ledger_id, payload.payer_account_id, payload.transaction_date
        )


def _operations(session, owner, body, booked, fee):
    payer, beneficiary = body.payer_ledger_id, body.beneficiary_ledger_id
    if payer == beneficiary:
        command = ExpenseCreate(
            account_id=body.payment_tool_id,
            transaction_date=body.transaction_date,
            recognition_date=body.transaction_date,
            asset_id=body.booked_asset_id,
            amount=booked.to_string(),
            splits=[PostingSplit(category_id=body.category_id, amount=booked.to_string())],
            fees=[
                FeeCreate(
                    account_id=body.payment_tool_id,
                    category_id=body.category_id,
                    asset_id=body.booked_asset_id,
                    amount=fee.to_string(),
                )
            ]
            if fee.minor_units
            else [],
        )
        result = _Posting(session, owner, body).post_expense(owner, payer, command, str(uuid4()))
        return dict(
            operation_id=result.id, advance_id=None, fee_operation_id=None, fee_advance_id=None
        )

    advances = _Advances(session, owner, body)

    def advance(amount):
        command = InterledgerAdvanceCreate(
            payer_ledger_id=payer,
            beneficiary_ledger_id=beneficiary,
            payer_account_id=body.payment_tool_id,
            expense_category_id=body.category_id,
            transaction_date=body.transaction_date,
            asset_id=body.booked_asset_id,
            amount=amount.to_string(),
        )
        return advances.advance(owner, command, str(uuid4()))

    principal = advance(booked)
    fee_receipt = advance(fee) if fee.minor_units else None
    return dict(
        operation_id=principal.beneficiary_operation_id,
        advance_id=principal.id,
        fee_operation_id=fee_receipt.beneficiary_operation_id if fee_receipt else None,
        fee_advance_id=fee_receipt.id if fee_receipt else None,
    )


class WebsiteExpenses(LedgerService):
    def post(self, owner, ledger, body, key, *, draft_id=None, raw_body=None):
        if not isinstance(key, str) or not _IDEMPOTENCY_KEY.fullmatch(key):
            raise LedgerError("invalid_idempotency_key", 422, "Use a valid idempotency key.")
        digest = _v2_hash(
            "website_expense" if draft_id is None else "expense_draft_confirm",
            ledger,
            body,
            raw_body,
            operation_id=draft_id,
        )
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger)
            previous = session.scalar(
                select(WebsiteExpenseRecord).where(
                    WebsiteExpenseRecord.ledger_id == ledger,
                    WebsiteExpenseRecord.command_key == key,
                )
            )
            if previous is not None:
                if digest != previous.request_hash:
                    raise LedgerError("idempotency_conflict", 409, "The original intent differs.")
                return WebsiteExpenseReceipt.model_validate(previous.receipt)
            if session.get(CommandReceipt, (ledger, key)) is not None:
                raise LedgerError(
                    "idempotency_conflict", 409, "The key belongs to an earlier ledger command."
                )
            require_pair(session, owner, body.beneficiary_ledger_id, body.payer_ledger_id, ledger)
            draft = None
            if draft_id is not None:
                draft = session.scalar(
                    select(ExpenseDraft)
                    .where(ExpenseDraft.ledger_id == ledger, ExpenseDraft.id == draft_id)
                    .with_for_update()
                )
                if draft is None:
                    raise _not_found()
                if draft.status != "pending" or body.expected_version != draft.version:
                    raise LedgerError("version_conflict", 409, "Review the current draft.")
                if draft.website_account_id != body.website_account_id:
                    raise LedgerError(
                        "source_mismatch", 422, "Keep the draft's original website account."
                    )
            elif body.website_account_id is None or body.expected_version is not None:
                raise LedgerError(
                    "invalid_source", 422, "Select a website account for this expense."
                )
            # Keep the merchant of an existing draft even if its directory entry was archived.
            website = None
            if body.website_account_id is not None:
                if draft is None:
                    account = active_website_account(session, ledger, body.website_account_id)
                else:
                    account = session.scalar(
                        select(WebsiteAccount).where(
                            WebsiteAccount.ledger_id == ledger,
                            WebsiteAccount.id == body.website_account_id,
                        )
                    )
                    if account is None:
                        raise _not_found()
                website = account.website_id
            require_charge_tool(
                session,
                owner,
                body.payer_ledger_id,
                body.payment_tool_id,
                body.transaction_date,
                snapshot=draft is not None
                and draft.payer_ledger_id == body.payer_ledger_id
                and draft.payment_tool_id == body.payment_tool_id,
            )
            assets = {
                a.asset_id: asset_definition(a)
                for a in self._assets(
                    session, sorted({body.original_asset_id, body.booked_asset_id})
                )
            }
            try:
                original = Amount.parse(body.original_amount, assets[body.original_asset_id])
                booked = Amount.parse(body.booked_amount, assets[body.booked_asset_id])
                fee = Amount.parse(body.fee_amount, assets[body.booked_asset_id])
            except MoneyError as error:
                raise _invalid_money(error) from None
            if original.minor_units <= 0 or booked.minor_units <= 0 or fee.minor_units < 0:
                raise LedgerError("amount_positive", 422, "Check the price, charge and fee.")
            if original.asset == booked.asset and original.minor_units != booked.minor_units:
                raise LedgerError(
                    "amount_mismatch", 422, "Same-currency principal amounts must agree."
                )
            operations = _operations(session, owner, body, booked, fee)
            result = WebsiteExpenseReceipt(
                **(
                    body.model_dump()
                    | dict(
                        ledger_id=ledger,
                        website_id=website,
                        draft_id=draft_id,
                        **operations,
                        original_amount=original.to_string(),
                        booked_amount=booked.to_string(),
                        fee_amount=fee.to_string(),
                    )
                )
            )
            session.add(
                WebsiteExpenseRecord(
                    id=body.id,
                    owner_id=owner,
                    ledger_id=ledger,
                    website_id=website,
                    website_account_id=body.website_account_id,
                    payment_tool_id=body.payment_tool_id,
                    payer_ledger_id=body.payer_ledger_id,
                    beneficiary_ledger_id=body.beneficiary_ledger_id,
                    operation_id=result.operation_id,
                    fee_operation_id=result.fee_operation_id,
                    transaction_date=body.transaction_date,
                    draft_id=draft_id,
                    command_key=key,
                    request_hash=digest,
                    receipt=result.model_dump(mode="json"),
                )
            )
            if draft is not None:
                draft.status = "posted"
                draft.version += 1
            return result

    def history(
        self,
        owner,
        ledger,
        *,
        website_id=None,
        website_account_id=None,
        payment_tool_id=None,
        limit=100,
        offset=0,
    ):
        record = WebsiteExpenseRecord
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            query = select(record.receipt).where(
                record.ledger_id == ledger, record.owner_id == owner
            )
            for field, value in [
                (record.website_id, website_id),
                (record.website_account_id, website_account_id),
                (record.payment_tool_id, payment_tool_id),
            ]:
                if value is not None:
                    query = query.where(field == value)
            rows = session.scalars(
                query.order_by(record.transaction_date.desc(), record.id)
                .offset(offset)
                .limit(limit)
            )
            return [WebsiteExpenseReceipt.model_validate(row) for row in rows]
