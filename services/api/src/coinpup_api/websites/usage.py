"""Historical and current references consulted by the existing account editor."""

from sqlalchemy import exists, or_, select

from coinpup_api.spending.models import WebsiteExpenseRecord
from coinpup_api.subscriptions.models import ExpenseDraft, ExpensePlan
from coinpup_api.websites.models import PaymentToolChange, WebsiteBinding


def has_active_links(session, ledger, tool):
    return session.scalar(
        select(
            or_(
                exists().where(
                    WebsiteBinding.payer_ledger_id == ledger,
                    WebsiteBinding.payment_tool_id == tool,
                    WebsiteBinding.ends_at.is_(None),
                ),
                exists().where(
                    ExpensePlan.payer_ledger_id == ledger,
                    ExpensePlan.payment_tool_id == tool,
                    ExpensePlan.status == "active",
                ),
            )
        )
    )


def has_tool_history(session, ledger, tool):
    references = [
        exists().where(table.payer_ledger_id == ledger, table.payment_tool_id == tool)
        for table in (WebsiteBinding, ExpensePlan, ExpenseDraft, WebsiteExpenseRecord)
    ]
    references.append(
        exists().where(
            PaymentToolChange.ledger_id == ledger,
            or_(
                PaymentToolChange.payment_tool_id == tool,
                PaymentToolChange.replacement_tool_id == tool,
            ),
        )
    )
    return session.scalar(select(or_(*references)))
