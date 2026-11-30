"""UTC civil dates with monthly clamping against the original anchor, never the last clamp."""

from calendar import monthrange
from datetime import date, timedelta
from uuid import UUID

from coinpup_api.business.recurrence_calendar import CalendarSchedule, RecurrenceError
from coinpup_api.subscriptions.schemas import UpcomingExpense
from coinpup_api.websites.tool_state import card_expiry


def occurrence(plan, index):
    if not plan.interval_months:
        return None if index else plan.anchor_date
    try:
        return CalendarSchedule(plan.anchor_date, "month", plan.interval_months).occurrence(index)
    except RecurrenceError:
        return None


def advance_to(plan, day):
    """Skip suspended periods on explicit resume; bounded even after a long absence."""
    if plan.interval_months:
        months = (day.year - plan.anchor_date.year) * 12 + day.month - plan.anchor_date.month
        plan.next_index = max(plan.next_index, months // plan.interval_months)
    due = occurrence(plan, plan.next_index)
    if due is not None and due < day:
        plan.next_index += 1


def add_days(day, count):
    return date.fromordinal(
        max(date.min.toordinal(), min(date.max.toordinal(), day.toordinal() + count))
    )


def card_dates(card_id: UUID, name, kind, details, start, end, locale="zh"):
    """One repayment per statement month. Expiry is the last valid calendar day."""
    notices = []

    def add(tag, due, zh, en):
        if start <= due <= end:
            label = zh if locale == "zh" else en
            notices.append(
                UpcomingExpense(
                    source_id=card_id, title=f"{name} · {label}"[:160], kind=tag, due_date=due
                )
            )

    expiry = card_expiry(kind, details)
    if expiry:
        add("card_expiry", expiry, "卡片到期", "Card expires")
    if kind != "credit_card":
        return notices
    anchor = details.get("annual_fee_date")
    if anchor:
        try:
            fee_date = date.fromisoformat(anchor)
        except ValueError:
            fee_date = None
        if fee_date is not None:
            for year in range(max(start.year, fee_date.year), end.year + 1):
                due = date(
                    year, fee_date.month, min(fee_date.day, monthrange(year, fee_date.month)[1])
                )
                add("card_fee", due, "信用卡年费", "Card annual fee")
    payment = details.get("payment_due_day", "")
    if payment.isascii() and payment.isdigit() and 1 <= int(payment) <= 31:
        # A statement with repayment day on/before statement day belongs to the preceding
        # statement month. The reminder itself falls on this month's repayment day.
        cursor = start.replace(day=1)
        while cursor <= end:
            last = monthrange(cursor.year, cursor.month)[1]
            add(
                "card_repayment",
                cursor.replace(day=min(int(payment), last)),
                "信用卡还款（转账）",
                "Card repayment (transfer)",
            )
            if cursor.year == 9999 and cursor.month == 12:
                break
            cursor = cursor.replace(day=last) + timedelta(days=1)
    return notices


def pending_due_count(plan, today):
    """Count drafts the worker still owes under the present terms at the UTC cutoff."""
    due = occurrence(plan, plan.next_index)
    if not plan.auto_generate or plan.status != "active" or due is None or due > today:
        return 0
    if not plan.interval_months:
        return 1
    months = (today.year - plan.anchor_date.year) * 12 + today.month - plan.anchor_date.month
    latest = months // plan.interval_months
    if occurrence(plan, latest) > today:
        latest -= 1
    return latest - plan.next_index + 1
