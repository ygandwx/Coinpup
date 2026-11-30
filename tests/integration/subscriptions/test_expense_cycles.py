"""Persisted fictional schedules, notification channels and unchanged cash journals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from coinpup_api.ledger.models import Journal, Ledger
from coinpup_api.ledger.schemas import AccountCreate, AccountUpdate, EntityCreate
from coinpup_api.ledger.service import LedgerError
from coinpup_api.reminders.delivery_job import run_reminder_delivery
from coinpup_api.reminders.inbox_models import ReminderInboxDelivery
from coinpup_api.reminders.models import ReminderEvent
from coinpup_api.subscriptions.calendar import card_dates, occurrence, pending_due_count
from coinpup_api.subscriptions.models import ExpenseDraft
from coinpup_api.subscriptions.schemas import (
    ExpectedExpenseVersion,
    ExpensePlanCreate,
    ExpensePlanTransition,
)
from coinpup_api.subscriptions.service import ExpenseService
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from tests.integration.ledger.test_posting_service_database import ledger_setup as ledger_setup
from tests.integration.reminders.test_email_delivery import capture

pytestmark = pytest.mark.integration


def create(s, **fields):
    body = ExpensePlanCreate(
        **(
            dict(
                id=uuid4(),
                title="Fictional monthly hosting",
                item_type="server",
                interval_months=1,
                anchor_date="2024-01-31",
                reminder_days=[7, 0],
                auto_generate=True,
                estimated_amount="0.01",
                original_asset_id="USD",
                booked_asset_id="EUR",
                payer_ledger_id=s["ledger"],
                payment_tool_id=s["account"].id,
                category_id=s["expenses"][0].id,
            )
            | fields
        )
    )
    return ExpenseService(s["engine"]).save(s["owner"], s["ledger"], body.id, body, create=True)


def test_down_days_month_end_replay_and_run_concurrently(ledger_setup):
    s = ledger_setup
    service = ExpenseService(s["engine"])
    plan = create(s, email_recipient="fictional@example.test")
    args = (s["owner"], s["ledger"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: service.tick(*args, date(2024, 3, 31)), range(2)))
    drafts = service.list_drafts(*args, None, 100, 0)
    assert [d.due_date for d in drafts] == [date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31)]
    assert all(
        d.status == "pending" and d.estimated_amount == "0.01" and d.plan_id == plan.id
        for d in drafts
    )
    assert service.list_plans(*args, 100, 0)[0].next_due_date == date(2024, 4, 30)
    expected = ExpectedExpenseVersion(expected_version=1)
    result = service.skip(*args, drafts[0].id, expected)
    assert result.status == "not_charged" and result.version == 2
    assert service.skip(*args, drafts[0].id, expected) == result
    assert len(service.list_drafts(*args, "pending", 100, 0)) == 2
    with s["engine"].connect() as conn:
        assert conn.scalar(select(func.count()).select_from(Journal)) == 0
        assert conn.scalar(select(func.count()).select_from(ReminderEvent)) == 6
    smtp = capture(*[{} for _ in range(6)])
    delivered = run_reminder_delivery(
        s["engine"], s["owner"], ledger=s["ledger"], connect=lambda: smtp
    )
    assert delivered["inbox"]["delivered"] == 6 and delivered["email"]["outcomes"] == {
        "accepted": 6
    }
    assert (
        run_reminder_delivery(
            s["engine"],
            s["owner"],
            ledger=s["ledger"],
            connect=lambda: pytest.fail("No repeat delivery"),
        )["inbox"]["delivered"]
        == 0
    )
    with pytest.raises(IntegrityError), s["engine"].begin() as db:
        db.execute(
            update(ExpenseDraft)
            .where(ExpenseDraft.id == drafts[1].id)
            .values(title="Fictional mutation")
        )


def test_anchor_frequencies_notes_only_and_resume(ledger_setup, monkeypatch):
    s = ledger_setup
    args = s["owner"], s["ledger"]
    service = ExpenseService(s["engine"])
    plan = create(s, interval_months=12, anchor_date="2024-02-29", auto_generate=False)
    service.tick(*args, date(2025, 2, 28))
    row = service.list_plans(*args, 100, 0)[0]
    assert row.id == plan.id and row.next_due_date == date(2026, 2, 28)
    assert service.list_drafts(*args, None, 100, 0) == []
    monkeypatch.setattr("coinpup_api.subscriptions.service.utc_today", lambda: date(2025, 2, 28))
    assert [e.due_date for e in service.agenda(*args, "en").upcoming] == [date(2025, 2, 28)]
    monkeypatch.setattr("coinpup_api.subscriptions.service.utc_today", lambda: date(2025, 3, 1))

    def state(status, version, **options):
        return service.transition(
            *args,
            plan.id,
            ExpensePlanTransition(expected_version=version, status=status, **options),
        )

    paused = state("deferred", row.version, defer_until=date(2027, 3, 1))
    with pytest.raises(LedgerError, match="review date"):
        state("active", paused.version)
    service.tick(*args, date(2026, 10, 1))
    monkeypatch.setattr("coinpup_api.subscriptions.service.utc_today", lambda: date(2027, 3, 2))
    resumed = state("active", paused.version)
    assert resumed.next_due_date == date(2028, 2, 29)
    assert state("cancelled", resumed.version).status == "cancelled"
    for interval, expected in [(0, None), (3, date(2024, 4, 30)), (5, date(2024, 6, 30))]:
        schedule = SimpleNamespace(
            anchor_date=date(2024, 1, 31),
            interval_months=interval,
            next_index=0,
            status="active",
            auto_generate=True,
        )
        assert occurrence(schedule, 1) == expected
        assert pending_due_count(schedule, date(2024, 1, 31)) == 1


def test_credit_terms_emit_three_distinct_reminders_without_payment(ledger_setup, monkeypatch):
    s = ledger_setup
    tool = s["structure"].create_account(
        s["owner"],
        s["ledger"],
        AccountCreate(
            name="Fictional Card",
            kind="credit_card",
            asset_ids=["USD", "EUR"],
            details={
                "statement_day": "12",
                "payment_due_day": "30",
                "annual_fee_amount": "19.25",
                "annual_fee_asset_id": "EUR",
                "annual_fee_date": "2020-02-29",
                "credit_limit": "1000.125",
                "expiry": "02/24",
                "card_reminder_locale": "en",
            },
        ),
    )
    assert tool.details["credit_limit_asset_id"] == "USD"
    assert tool.details["credit_limit"] == "1000.125"
    monkeypatch.setattr("coinpup_api.subscriptions.service.utc_today", lambda: date(2024, 2, 29))
    service = ExpenseService(s["engine"])
    agenda = service.agenda(s["owner"], s["ledger"], "en")
    assert all(n.due_date <= date(2024, 2, 29) for n in agenda.upcoming)
    assert {n.kind for n in agenda.upcoming if n.due_date == date(2024, 2, 29)} == {
        "card_expiry",
        "card_fee",
        "card_repayment",
    }
    for _ in range(2):
        service.tick(s["owner"], s["ledger"], date(2024, 2, 29))
    run_reminder_delivery(s["engine"], s["owner"], ledger=s["ledger"])
    with s["engine"].connect() as conn:
        titles = conn.scalars(select(ReminderInboxDelivery.title)).all()
        assert len(titles) == 3
        assert any("transfer" in t for t in titles)
        assert conn.scalar(select(func.count()).select_from(Journal)) == 0
    assert {
        n.kind
        for n in card_dates(
            tool.id, "Fictional", "debit_card", tool.details, date(2024, 2, 29), date(2024, 2, 29)
        )
    } == {"card_expiry"}
    with pytest.raises(IntegrityError, match="identity is immutable"), s["engine"].begin() as db:
        db.execute(
            update(Ledger).where(Ledger.id == s["ledger"]).values(base_asset_id="EUR", version=2)
        )
    retained = s["structure"].update_account(
        s["owner"],
        s["ledger"],
        tool.id,
        AccountUpdate(expected_version=1, name="Fictional renamed card"),
    )
    assert (
        retained.details["credit_limit_asset_id"] == "USD"
        and retained.details["annual_fee_asset_id"] == "EUR"
    )


def test_plan_validation_and_ledger_isolation(ledger_setup):
    s = ledger_setup
    other = s["structure"].create_entity(
        s["owner"],
        EntityCreate(name="Fictional other ledger", kind="personal", base_asset_id="USD"),
    )
    with pytest.raises(LedgerError, match="precision"):
        create(s, estimated_amount="0.001")
    with pytest.raises(LedgerError, match="interledger"):
        create(s, payer_ledger_id=other.ledger.id)
    with pytest.raises(LedgerError, match="designated account"):
        s["structure"].create_account(
            s["owner"],
            s["ledger"],
            AccountCreate(
                name="Fictional debit",
                kind="debit_card",
                asset_ids=["USD"],
                details={"annual_fee_amount": "10"},
            ),
        )
    plan = create(s, anchor_date="2025-01-31", interval_months=0)
    service = ExpenseService(s["engine"])
    service.tick(s["owner"], s["ledger"], date(2025, 1, 31))
    assert service.list_drafts(s["owner"], other.ledger.id, None, 100, 0) == []
    assert service.list_plans(s["owner"], s["ledger"], 100, 0)[0].status == "finished"
    (draft,) = service.list_drafts(s["owner"], s["ledger"], None, 100, 0)
    assert draft.plan_id == plan.id
    with pytest.raises(LedgerError, match="not found"):
        service.skip(
            s["owner"], other.ledger.id, draft.id, ExpectedExpenseVersion(expected_version=1)
        )


def test_long_outage_commits_successive_versions_and_exact_replay(ledger_setup):
    from coinpup_api.sync.models import ChangeLog

    s = ledger_setup
    plan = create(s, anchor_date="2022-01-31", reminder_days=[0])
    service = ExpenseService(s["engine"])
    for _ in range(2):
        service.tick(s["owner"], s["ledger"], date(2024, 6, 30))
    drafts = service.list_drafts(s["owner"], s["ledger"], "pending", 100, 0)
    assert len(drafts) == 30 and len({d.due_date for d in drafts}) == 30
    with s["engine"].connect() as conn:
        versions = conn.scalars(
            select(ChangeLog.entity_version)
            .where(ChangeLog.entity_type == "expense_plans", ChangeLog.entity_id == str(plan.id))
            .order_by(ChangeLog.seq)
        ).all()
    assert versions == [1, 2, 3]


def test_automatic_worker_delivers_only_schedule_notices(ledger_setup, monkeypatch):
    from coinpup_api.jobs.subscriptions import run_subscriptions

    from tests.integration.reminders.test_inbox_delivery import configure
    from tests.integration.reminders.test_storage import create as create_manual

    s = ledger_setup
    manual = create_manual(
        s,
        event_kind="tax",
        title="Fictional manually scheduled event",
        manual_due_date=date(2024, 3, 31),
        manual_reason="Fictional date",
    )
    configure(s, manual, inbox_enabled=True)
    create(
        s,
        interval_months=0,
        anchor_date="2024-03-31",
        reminder_days=[0],
        email_recipient="fictional@example.test",
    )
    monkeypatch.setattr("coinpup_api.jobs.subscriptions.utc_today", lambda: date(2024, 3, 31))
    smtp = capture({})
    for _ in range(2):
        assert run_subscriptions(s["engine"], mail={"connect": lambda: smtp}) == 0
    assert smtp.send_message.call_count == 1
    with s["engine"].connect() as conn:
        assert conn.scalars(select(ReminderInboxDelivery.event_kind)).all() == ["scheduled"]


def test_retired_credit_card_only_reminds_for_unsettled_debt(ledger_setup, monkeypatch):
    from coinpup_api.ledger.posting_schemas import TransferCreate
    from coinpup_api.websites.lifecycle import PaymentToolService
    from coinpup_api.websites.schemas import PaymentToolLifecycle

    from tests.integration.ledger.test_posting_service_database import classified

    s = ledger_setup
    owner, ledger = s["owner"], s["ledger"]
    card = s["structure"].create_account(
        owner,
        ledger,
        AccountCreate(
            name="Fictional old card",
            kind="credit_card",
            asset_ids=["USD", "EUR"],
            details={
                "payment_due_day": "28",
                "annual_fee_date": "2024-02-28",
                "annual_fee_amount": "5",
                "annual_fee_asset_id": "USD",
                "expiry": "02/99",
            },
        ),
    )
    s["posting"].post_expense(
        owner, ledger, classified(s, account_id=card.id, amount="5.00"), "fictional-card-purchase"
    )
    tools = PaymentToolService(s["engine"])
    for state in ("frozen", "lost", "disabled", "closed"):
        impact = tools.preview(owner, ledger, card.id)
        tools.change(
            owner,
            ledger,
            card.id,
            PaymentToolLifecycle(
                status=state, reason="Fictional lifecycle", preview_token=impact.preview_token
            ),
        )
        monkeypatch.setattr(
            "coinpup_api.subscriptions.service.utc_today", lambda: date(2099, 2, 28)
        )
        agenda = ExpenseService(s["engine"]).agenda(owner, ledger, "en")
        assert {n.kind for n in agenda.upcoming if n.source_id == card.id} == {"card_repayment"}
    s["posting"].post_transfer(
        owner,
        ledger,
        TransferCreate(
            source_account_id=s["account"].id,
            destination_account_id=card.id,
            asset_id="USD",
            amount="5",
            transaction_date="2024-02-28",
        ),
        "fictional-card-repayment",
    )
    assert ExpenseService(s["engine"]).agenda(owner, ledger, "en").upcoming == []
    from coinpup_api.ledger.models import JournalLine

    with s["engine"].connect() as conn:
        assert (
            conn.scalar(select(func.sum(JournalLine.amount)).where(JournalLine.role == "expense"))
            == 5
        )
