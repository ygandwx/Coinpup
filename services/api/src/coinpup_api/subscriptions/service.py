"""Owner-scoped expense plans, reviewed transitions and immutable pending snapshots."""

from datetime import UTC, datetime
from uuid import uuid5

from sqlalchemy import func, select

from coinpup_api.ledger.account_private_data import read_details
from coinpup_api.ledger.common import asset_definition
from coinpup_api.ledger.errors import MoneyError
from coinpup_api.ledger.models import Account, AccountAsset, Category, JournalLine
from coinpup_api.ledger.money import Amount
from coinpup_api.ledger.service import LedgerError, LedgerService, _not_found, _page, _version
from coinpup_api.subscriptions.calendar import add_days, advance_to, card_dates, occurrence
from coinpup_api.subscriptions.models import CardReminderClock, ExpenseDraft, ExpensePlan
from coinpup_api.subscriptions.notices import emit_notice
from coinpup_api.subscriptions.schemas import (
    ExpenseAgenda,
    ExpenseDraftView,
    ExpensePlanView,
    UpcomingExpense,
)
from coinpup_api.websites.service import (
    active_website_account,
    current_binding,
    require_pair,
    require_tool,
)
from coinpup_api.websites.tool_state import card_expiry, latest_tool_state


def utc_today():
    return datetime.now(UTC).date()


def _owned(session, table, ledger, identifier):
    row = session.get(table, identifier)
    if row is None or row.ledger_id != ledger:
        raise _not_found()
    return row


def _plan_view(row):
    view = ExpensePlanView.model_validate(row)
    if row.status not in ("cancelled", "finished"):
        view.next_due_date = occurrence(row, row.next_index)
    return view


def _cards(session, ledger):
    return session.scalars(
        select(Account)
        .where(
            Account.ledger_id == ledger,
            Account.kind.in_(("credit_card", "debit_card")),
            Account.archived.is_(False),
        )
        .order_by(Account.id)
    )


def _card_agenda(session, card, details, start, end, locale):
    notices = card_dates(card.id, card.name, card.kind, details, start, end, locale)
    if not notices:
        return []
    explicit = latest_tool_state(session, card.ledger_id, card.id)
    expiry = card_expiry(card.kind, details)
    # Natural expiration is evaluated at the due date. A worker coming back online
    # still delivers the expired card's final reminder, including its last valid day.
    eligible = [
        notice
        for notice in notices
        if explicit == "active" and (expiry is None or notice.due_date <= expiry)
    ]
    owed = [
        notice for notice in notices if notice not in eligible and notice.kind == "card_repayment"
    ]
    if not owed:
        return eligible
    # A retired instrument incurs no new scheduled fees. A credit balance owed in
    # any one currency still warrants a repayment reminder until a transfer settles it.
    if card.kind == "credit_card":
        debt = (
            select(JournalLine.asset_id)
            .where(
                JournalLine.ledger_id == card.ledger_id,
                JournalLine.account_id == card.id,
                JournalLine.role == "account",
            )
            .group_by(JournalLine.asset_id)
            .having(func.sum(JournalLine.amount) < 0)
        )
        if session.scalar(select(debt.exists())):
            return eligible + owed
    return eligible


def _card_notices(session, owner, ledger, today):
    for card in _cards(session, ledger):
        clock = session.get(CardReminderClock, card.id)
        start = (
            min(today, add_days(clock.scanned_through, 1))
            if clock
            else min(today, card.created_at.date())
        )
        details = read_details(card)
        locale = "en" if details.get("card_reminder_locale") == "en" else "zh"
        for notice in _card_agenda(session, card, details, start, add_days(today, 7), locale):
            for lead in (7, 0):
                if start <= add_days(notice.due_date, -lead) <= today:
                    emit_notice(
                        session,
                        owner,
                        ledger,
                        card.id,
                        notice.kind,
                        notice.title,
                        notice.due_date,
                        lead,
                        locale,
                        details.get("card_reminder_email") or None,
                    )
        if clock is None:
            session.add(CardReminderClock(id=card.id, ledger_id=ledger, scanned_through=today))
        elif clock.scanned_through < today:
            clock.scanned_through = today


_SNAPSHOT_FIELDS = (
    "title",
    "ledger_id",
    "owner_id",
    "payer_ledger_id",
    "website_account_id",
    "payment_tool_id",
    "category_id",
    "original_asset_id",
    "booked_asset_id",
    "estimated_amount",
)


def _scan_plan(session, plan, today, *, max_due=None):
    first = next_index = index = plan.next_index
    horizon = add_days(today, max(plan.reminder_days))
    while (due := occurrence(plan, index)) is not None and due <= horizon:
        for lead in plan.reminder_days:
            if add_days(due, -lead) <= today:
                emit_notice(
                    session,
                    plan.owner_id,
                    plan.ledger_id,
                    plan.id,
                    "subscription",
                    plan.title,
                    due,
                    lead,
                    plan.locale,
                    plan.email_recipient,
                )
        if due <= today:
            if plan.auto_generate:
                session.add(
                    ExpenseDraft(
                        id=uuid5(plan.id, f"expense-draft/{due}"),
                        plan_id=plan.id,
                        due_date=due,
                        status="pending",
                        **{key: getattr(plan, key) for key in _SNAPSHOT_FIELDS},
                    )
                )
            next_index = index + 1
            if max_due and next_index - first >= max_due:
                break
        index += 1
    plan.next_index = next_index
    if occurrence(plan, plan.next_index) is None:
        plan.status = "finished"


def settle_due_plan(session, plan, today=None):
    """Capture pre-edit occurrences under the caller's write lock and original tool."""
    if plan.status == "active":
        _scan_plan(session, plan, today or utc_today())


class ExpenseService(LedgerService):
    def _values(self, session, owner, ledger, body):
        values = body.model_dump(exclude={"id", "expected_version"})
        if body.website_account_id:
            active_website_account(session, ledger.id, body.website_account_id)
            binding = current_binding(session, ledger.id, body.website_account_id)
            if binding and body.payment_tool_id is None and body.payer_ledger_id is None:
                values["payment_tool_id"], values["payer_ledger_id"] = (
                    binding.payment_tool_id,
                    binding.payer_ledger_id,
                )
        payer = values["payer_ledger_id"] or ledger.id
        values["payer_ledger_id"] = payer
        require_pair(session, owner, ledger.id, payer)
        if values["payment_tool_id"]:
            tool = require_tool(session, owner, payer, values["payment_tool_id"])
            if body.booked_asset_id:
                link = session.get(AccountAsset, (tool.id, body.booked_asset_id))
                if link is None or link.ledger_id != payer or not link.enabled:
                    raise LedgerError(
                        "expense_tool_asset", 422, "Select an enabled currency on the payment tool."
                    )
        if body.category_id:
            row = _owned(session, Category, ledger.id, body.category_id)
            if row.kind != "expense" or row.archived:
                raise LedgerError("expense_category", 422, "Select an active expense category.")
        if body.estimated_amount is not None:
            values["original_asset_id"] = body.original_asset_id or ledger.base_asset_id
        identifiers = {values[k] for k in ("original_asset_id", "booked_asset_id") if values[k]}
        assets = {r.asset_id: r for r in self._assets(session, identifiers)} if identifiers else {}
        if body.estimated_amount is not None:
            try:
                amount = Amount.parse(
                    body.estimated_amount, asset_definition(assets[values["original_asset_id"]])
                )
            except MoneyError as error:
                raise LedgerError(
                    error.code, 422, "Verify the estimate and its precision."
                ) from None
            if amount.minor_units < 0:
                raise LedgerError("expense_estimate", 422, "The estimate must be nonnegative.")
            values["estimated_amount"] = amount.to_decimal()
        return values

    def save(self, owner, ledger_id, identifier, body, *, create):
        with self._transaction(owner, write=True, read_committed=True) as session:
            # Resolve the beneficiary without a row lock. require_pair then locks both
            # ledgers, followed by their entities, in the same order as interledger posting.
            ledger, _ = self._ledger(session, owner, ledger_id)
            values = self._values(session, owner, ledger, body)
            if create:
                row = ExpensePlan(
                    id=identifier,
                    owner_id=owner,
                    ledger_id=ledger_id,
                    status="active",
                    next_index=0,
                    **values,
                )
                session.add(row)
            else:
                row = _owned(session, ExpensePlan, ledger_id, identifier)
                _version(row, body.expected_version)
                settle_due_plan(session, row)
                if row.status in ("finished", "cancelled"):
                    raise LedgerError(
                        "expense_plan_closed", 409, "Create a new plan for a closed schedule."
                    )
                if row.next_index and (row.anchor_date, row.interval_months) != (
                    body.anchor_date,
                    body.interval_months,
                ):
                    raise LedgerError(
                        "expense_plan_calendar",
                        409,
                        "Use a new plan after the calendar has been used.",
                    )
                for key, value in values.items():
                    setattr(row, key, value)
                row.version += 1
            session.flush()
            return _plan_view(row)

    def transition(self, owner, ledger, identifier, body):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger)
            row = _owned(session, ExpensePlan, ledger, identifier)
            if body.status == "active" and row.status != "active":
                require_pair(session, owner, ledger, row.payer_ledger_id)
            else:
                self._ledger(session, owner, ledger, write=True)
            _version(row, body.expected_version)
            if row.status in ("finished", "cancelled"):
                raise LedgerError("expense_plan_closed", 409, "A closed schedule cannot resume.")
            if row.status == "active" and body.status != "active":
                # Preserve already due cycles before giving effect to the suspension.
                _scan_plan(session, row, utc_today())
                if row.status == "finished":
                    row.version += 1
                    session.flush()
                    return _plan_view(row)
            if body.status == "deferred" and body.defer_until <= utc_today():
                raise LedgerError("expense_defer_date", 422, "Select a future review date.")
            if body.status == "active" and row.status != "active":
                if row.defer_until and utc_today() < row.defer_until:
                    raise LedgerError(
                        "expense_deferred", 409, "The deferred review date has not arrived."
                    )
                if row.payment_tool_id:
                    require_tool(session, owner, row.payer_ledger_id, row.payment_tool_id)
                advance_to(row, utc_today())
            row.status, row.defer_until = body.status, body.defer_until
            if occurrence(row, row.next_index) is None:
                row.status = "finished"
                row.defer_until = None
            row.version += 1
            session.flush()
            return _plan_view(row)

    def list_plans(self, owner, ledger, limit, offset):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            return [
                _plan_view(p)
                for p in session.scalars(
                    select(ExpensePlan)
                    .where(ExpensePlan.ledger_id == ledger)
                    .order_by(ExpensePlan.title, ExpensePlan.id)
                    .limit(limit)
                    .offset(offset)
                )
            ]

    def list_drafts(self, owner, ledger, status, limit, offset):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            return self._drafts(session, ledger, status, limit, offset)

    @staticmethod
    def _drafts(session, ledger, status, limit, offset):
        stmt = select(ExpenseDraft).where(ExpenseDraft.ledger_id == ledger)
        if status:
            stmt = stmt.where(ExpenseDraft.status == status)
        return [
            ExpenseDraftView.model_validate(d)
            for d in session.scalars(
                stmt.order_by(ExpenseDraft.due_date, ExpenseDraft.id).limit(limit).offset(offset)
            )
        ]

    def skip(self, owner, ledger, identifier, body):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger, write=True)
            draft = _owned(session, ExpenseDraft, ledger, identifier)
            if draft.status == "not_charged" and body.expected_version in (
                draft.version - 1,
                draft.version,
            ):
                return ExpenseDraftView.model_validate(draft)
            _version(draft, body.expected_version)
            if draft.status != "pending":
                raise LedgerError(
                    "expense_draft_closed", 409, "Only pending expenses can be marked uncharged."
                )
            draft.status = "not_charged"
            draft.version += 1
            session.flush()
            return ExpenseDraftView.model_validate(draft)

    def tick(self, owner, ledger, today):
        with self._transaction(owner, read_only=True) as session:
            _, entity = self._ledger(session, owner, ledger)
            if entity.archived:
                return
            plans = session.scalars(
                select(ExpensePlan.id)
                .where(ExpensePlan.ledger_id == ledger, ExpensePlan.status == "active")
                .order_by(ExpensePlan.id)
            ).all()
        for plan_id in plans:
            # A long outage commits progress in bounded chunks without holding the
            # shared write lock for the rest of the ledger or stranding a partial draft.
            while True:
                with self._transaction(owner, write=True, read_committed=True) as session:
                    self._ledger(session, owner, ledger, write=True)
                    plan = _owned(session, ExpensePlan, ledger, plan_id)
                    if plan.status != "active":
                        break
                    previous = plan.next_index
                    _scan_plan(session, plan, today, max_due=24)
                    if previous != plan.next_index:
                        plan.version += 1
                    due = occurrence(plan, plan.next_index)
                    if due is None or due > today:
                        break
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger, write=True)
            _card_notices(session, owner, ledger, today)

    def agenda(self, owner, ledger, locale):
        today = utc_today()
        end = add_days(today, 31)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            upcoming = []
            for row in session.scalars(
                select(ExpensePlan).where(
                    ExpensePlan.ledger_id == ledger,
                    ExpensePlan.status.in_(("active", "deferred", "finished")),
                )
            ):
                if row.status == "deferred":
                    if row.defer_until <= end:
                        upcoming.append(
                            UpcomingExpense(
                                source_id=row.id,
                                title=row.title,
                                kind="subscription",
                                due_date=row.defer_until,
                            )
                        )
                    continue
                # Windowed projection stays useful before a delayed worker catches up,
                # and includes today's occurrence even after its cursor has advanced.
                months = (
                    (today.year - row.anchor_date.year) * 12 + today.month - row.anchor_date.month
                )
                index = max(0, months // row.interval_months) if row.interval_months else 0
                while (due := occurrence(row, index)) is not None and due <= end:
                    if due >= today and (index >= row.next_index or due == today):
                        upcoming.append(
                            UpcomingExpense(
                                source_id=row.id, title=row.title, kind="subscription", due_date=due
                            )
                        )
                    index += 1
            for card in _cards(session, ledger):
                upcoming.extend(_card_agenda(session, card, read_details(card), today, end, locale))
            return ExpenseAgenda(
                drafts=self._drafts(session, ledger, "pending", 100, 0),
                upcoming=sorted(upcoming, key=lambda n: (n.due_date, n.title, n.source_id))[:100],
            )
