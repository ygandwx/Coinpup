"""Reviewed charges retain merchant facts while using real ledger permissions and postings."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
from coinpup_api.ledger.models import FinancialOperation, JournalLine
from coinpup_api.ledger.schemas import AccountCreate, CategoryCreate, EntityCreate
from coinpup_api.ledger.service import LedgerError, LedgerService
from coinpup_api.settlement.schemas import InterledgerSettings
from coinpup_api.settlement.service import InterledgerService
from coinpup_api.spending.models import WebsiteExpenseRecord
from coinpup_api.spending.schemas import WebsiteExpenseCreate
from coinpup_api.spending.service import WebsiteExpenses
from coinpup_api.subscriptions.schemas import ExpectedExpenseVersion, ExpensePlanCreate
from coinpup_api.subscriptions.service import ExpenseService
from coinpup_api.websites.lifecycle import PaymentToolService
from coinpup_api.websites.schemas import (
    PaymentToolLifecycle,
    WebsiteAccountCreate,
    WebsiteBindingChange,
    WebsiteCreate,
)
from coinpup_api.websites.service import WebsiteService
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration
DAY = date(2028, 2, 29)


def setup_charge(engine, owner, cross=False):
    ledger_service = LedgerService(engine)
    site_service = WebsiteService(engine)

    def ledger(name):
        return ledger_service.create_entity(
            owner, EntityCreate(kind="personal", name=name, base_asset_id="USD")
        ).ledger.id

    beneficiary = ledger("Fictional domain company")
    payer = ledger("Fictional hosting company") if cross else beneficiary
    card = ledger_service.create_account(
        owner, payer, AccountCreate(name="Fictional tool", kind="credit_card", asset_ids=["USD"])
    )
    category = ledger_service.create_category(
        owner, beneficiary, CategoryCreate(name="Fictional software", kind="expense")
    )
    site = site_service.save_website(
        owner, beneficiary, WebsiteCreate(name="Fictional site", url="https://fictional.example")
    )
    account = site_service.save_account(
        owner,
        beneficiary,
        WebsiteAccountCreate(website_id=site.id, identifier="fictional@example.invalid"),
    )
    body = WebsiteExpenseCreate(
        id=uuid4(),
        website_account_id=account.id,
        payer_ledger_id=payer,
        beneficiary_ledger_id=beneficiary,
        payment_tool_id=card.id,
        category_id=category.id,
        original_asset_id="EUR",
        original_amount="2.00",
        booked_asset_id="USD",
        booked_amount="2.12",
        fee_amount="0.03",
        transaction_date=DAY,
    )
    return beneficiary, site, account, body


def totals(engine):
    with engine.connect() as db:
        return db.execute(
            select(JournalLine.role, JournalLine.asset_id, func.sum(JournalLine.amount)).group_by(
                JournalLine.role, JournalLine.asset_id
            )
        ).all()


def test_cross_currency_charge_receipt_filters_and_atomic_replacement(structure_database):
    engine, owner = structure_database
    ledger, site, account, body = setup_charge(engine, owner)
    websites, tools, spend = (
        WebsiteService(engine),
        PaymentToolService(engine),
        WebsiteExpenses(engine),
    )
    for a in (
        account,
        websites.save_account(
            owner,
            ledger,
            WebsiteAccountCreate(
                website_id=websites.save_website(
                    owner, ledger, WebsiteCreate(name="Other fictional host")
                ).id,
                identifier="fictional-host-id",
            ),
        ),
    ):
        websites.bind(
            owner,
            ledger,
            a.id,
            WebsiteBindingChange(
                expected_version=a.version,
                payer_ledger_id=ledger,
                payment_tool_id=body.payment_tool_id,
            ),
        )
    receipt = spend.post(owner, ledger, body, "charge")
    assert (receipt.original_amount, receipt.booked_amount, receipt.fee_amount) == (
        "2.00",
        "2.12",
        "0.03",
    )
    before = totals(engine)
    assert {role: str(v) for role, asset, v in before if asset == "USD"} == {
        "account": "-2.150000000000000000",
        "expense": "2.150000000000000000",
    }
    assert spend.history(
        owner,
        ledger,
        website_id=site.id,
        website_account_id=account.id,
        payment_tool_id=body.payment_tool_id,
    ) == [receipt]
    assert spend.history(owner, ledger, website_id=uuid4()) == []
    preview = tools.preview(owner, ledger, body.payment_tool_id)
    assert len(preview.bindings) == 2
    new = LedgerService(engine).create_account(
        owner,
        ledger,
        AccountCreate(kind="debit_card", name="Fictional replacement", asset_ids=["USD"]),
    )
    tools.change(
        owner,
        ledger,
        body.payment_tool_id,
        PaymentToolLifecycle(
            status="disabled",
            reason="Fictional renewal",
            replacement_tool_id=new.id,
            preview_token=preview.preview_token,
        ),
    )
    assert spend.post(owner, ledger, body, "charge") == receipt
    assert spend.history(owner, ledger, payment_tool_id=new.id) == []
    assert totals(engine) == before
    with pytest.raises(LedgerError) as changed:
        spend.post(owner, ledger, body.model_copy(update={"fee_amount": "0.030"}), "charge")
    assert changed.value.code == "idempotency_conflict"
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(update(WebsiteExpenseRecord).values(payment_tool_id=new.id))


def test_interledger_gate_balances_foreign_owner_and_rejected_amounts(structure_database):
    engine, owner = structure_database
    ledger, _, _, body = setup_charge(engine, owner, cross=True)
    spend = WebsiteExpenses(engine)
    with pytest.raises(LedgerError) as disabled:
        spend.post(owner, ledger, body, "first")
    assert disabled.value.code == "interledger_disabled"
    other = uuid4()
    with pytest.raises(LedgerError) as denied:
        spend.history(other, ledger)
    assert denied.value.status == 404
    InterledgerService(engine).set_enabled(owner, InterledgerSettings(enabled=True))
    for overrides in [
        {"original_amount": "1.001"},
        {"fee_amount": "0.009"},
        {"booked_amount": "0"},
        {"payer_ledger_id": uuid4()},
        {"category_id": uuid4()},
        {"payer_ledger_id": ledger},
    ]:
        with pytest.raises(LedgerError):
            spend.post(owner, ledger, body.model_copy(update=overrides), "first")
    assert totals(engine) == []
    result = spend.post(owner, ledger, body, "first")
    assert result.advance_id and result.fee_advance_id
    assert result.fee_operation_id != result.operation_id
    # A different key with this previously used client ID fails only when the outer
    # record flushes, after both charge and fee have run. Neither pair may escape.
    before = totals(engine)
    with pytest.raises(LedgerError) as duplicate:
        spend.post(owner, ledger, body, "second-identity")
    assert duplicate.value.status == 409
    assert totals(engine) == before
    assert spend.post(owner, ledger, body, "first") == result
    with engine.connect() as db:
        rows = db.execute(
            select(
                JournalLine.ledger_id, JournalLine.asset_id, func.sum(JournalLine.amount)
            ).group_by(JournalLine.ledger_id, JournalLine.asset_id)
        ).all()
        assert {row[0] for row in rows} == {ledger, body.payer_ledger_id}
        assert all(asset == "USD" and amount == 0 for _, asset, amount in rows)


def test_confirm_one_draft_once_and_skip_without_posting(structure_database):
    engine, owner = structure_database
    ledger, _, _, body = setup_charge(engine, owner)
    plans, spend = ExpenseService(engine), WebsiteExpenses(engine)
    plan = ExpensePlanCreate(
        id=uuid4(),
        title="Fictional hosted subscription",
        item_type="server",
        anchor_date="2028-01-31",
        interval_months=1,
        reminder_days=[0],
        auto_generate=True,
        website_account_id=body.website_account_id,
        payment_tool_id=body.payment_tool_id,
        category_id=body.category_id,
        original_asset_id="EUR",
        booked_asset_id="USD",
        estimated_amount="2",
    )
    plans.save(owner, ledger, plan.id, plan, create=True)
    plans.tick(owner, ledger, DAY)
    drafts = plans.list_drafts(owner, ledger, "pending", 100, 0)
    assert {d.due_date for d in drafts} == {date(2028, 1, 31), DAY}
    assert totals(engine) == []
    skipped, target = sorted(drafts, key=lambda d: d.due_date)
    plans.skip(owner, ledger, skipped.id, ExpectedExpenseVersion(expected_version=skipped.version))
    cmd = body.model_copy(update={"expected_version": target.version})
    with pytest.raises(LedgerError) as rejected:
        spend.post(owner, ledger, cmd, "bill", draft_id=skipped.id)
    assert rejected.value.status == 409
    with ThreadPoolExecutor(2) as pool:
        receipts = list(
            pool.map(lambda _: spend.post(owner, ledger, cmd, "bill", draft_id=target.id), range(2))
        )
    assert receipts[0] == receipts[1]
    assert plans.list_drafts(owner, ledger, "posted", 100, 0)[0].id == target.id
    with pytest.raises(LedgerError) as duplicate:
        spend.post(
            owner, ledger, cmd.model_copy(update={"id": uuid4()}), "different", draft_id=target.id
        )
    assert duplicate.value.status == 409
    assert plans.list_drafts(owner, ledger, "not_charged", 100, 0)[0].id == skipped.id
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(FinancialOperation)) == 1


def test_reviewed_and_ordinary_charges_cannot_share_a_ledger_command_key(structure_database):
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import ExpenseCreate, PostingSplit

    engine, owner = structure_database
    ledger, _, _, body = setup_charge(engine, owner)
    reviewed, posting = WebsiteExpenses(engine), PostingService(engine)
    ordinary = ExpenseCreate(
        account_id=body.payment_tool_id,
        asset_id="USD",
        amount="1.00",
        transaction_date=DAY,
        recognition_date=DAY,
        splits=[PostingSplit(category_id=body.category_id, amount="1.00")],
    )
    cash = posting.post_expense(owner, ledger, ordinary, "ordinary-first")
    with pytest.raises(LedgerError) as reused:
        reviewed.post(owner, ledger, body, "ordinary-first")
    assert reused.value.code == "idempotency_conflict"
    receipt = reviewed.post(owner, ledger, body, "merchant-first")
    with pytest.raises(LedgerError) as reverse:
        posting.post_expense(owner, ledger, ordinary, "merchant-first")
    assert reverse.value.status == 409
    assert posting.post_expense(owner, ledger, ordinary, "ordinary-first") == cash
    assert reviewed.post(owner, ledger, body, "merchant-first") == receipt
    with engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(FinancialOperation)) == 2
