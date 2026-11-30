"""Materialize a due lead into the existing revisioned notification and delivery pipeline."""

from uuid import uuid5

from coinpup_api.ledger.service import LedgerError
from coinpup_api.reminders.delivery_commands import store_clock
from coinpup_api.reminders.delivery_models import ReminderDeliveryConfig
from coinpup_api.reminders.delivery_plan import project_delivery_plan
from coinpup_api.reminders.models import ReminderEvent


def emit_notice(session, owner, ledger, source, kind, title, due, lead, locale, recipient):
    identifier = uuid5(source, f"expense-notice/{kind}/{due.isoformat()}/{lead}")
    previous = session.get(ReminderEvent, identifier)
    if previous is not None:
        if (
            previous.ledger_id != ledger
            or previous.event_kind != "scheduled"
            or previous.manual_due_date != due
        ):
            raise LedgerError("expense_notice_conflict", 409, "The reminder identity is in use.")
        return
    event = ReminderEvent(
        id=identifier,
        ledger_id=ledger,
        last_actor_id=owner,
        last_action="create",
        event_kind="scheduled",
        title=title,
        evaluation_status="missing_parameters",
        manual_due_date=due,
        manual_reason="Scheduled expense or payment instrument terms.",
    )
    session.add(event)
    session.flush()
    config = ReminderDeliveryConfig(
        id=uuid5(identifier, "delivery"),
        ledger_id=ledger,
        event_id=identifier,
        last_actor_id=owner,
        last_action="create",
        enabled=True,
        lead_days=lead,
        timezone="UTC",
        minute=0,
        locale=locale,
        inbox_enabled=True,
        email_enabled=recipient is not None,
        email_recipient=recipient,
    )
    store_clock(config, project_delivery_plan(config, event, entity_archived=False))
    session.add(config)
    session.flush()
