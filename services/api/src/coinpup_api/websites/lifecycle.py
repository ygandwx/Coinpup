"""Preview and commit a payment tool change against exactly the reviewed set of rows."""

import hashlib
import json
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from coinpup_api import private_fields
from coinpup_api.ledger.models import Account, AccountAsset
from coinpup_api.ledger.service import LedgerError, LedgerService, _not_found, _page
from coinpup_api.subscriptions.calendar import pending_due_count
from coinpup_api.subscriptions.models import ExpenseDraft, ExpensePlan
from coinpup_api.subscriptions.service import settle_due_plan, utc_today
from coinpup_api.websites.models import PaymentToolChange, Website, WebsiteAccount, WebsiteBinding
from coinpup_api.websites.schemas import (
    AffectedBinding,
    AffectedDraft,
    AffectedSubscription,
    PaymentToolChangeView,
    PaymentToolImpact,
    PaymentToolSummary,
)
from coinpup_api.websites.service import replace_binding, require_pair, require_tool, scoped
from coinpup_api.websites.tool_state import effective_tool_status, expires_on, latest_state_query


def affected(model, payer, tool):
    return (
        select(model)
        .where(model.payer_ledger_id == payer, model.payment_tool_id == tool)
        .order_by(model.id)
    )


def impact(session, ledger, tool, today):
    account = scoped(session, Account, ledger, tool)
    if account.account_class != "money":
        raise _not_found()
    linked = session.execute(
        affected(WebsiteBinding, ledger, tool)
        .add_columns(WebsiteAccount.version, Website.version)
        .join(
            WebsiteAccount,
            (WebsiteAccount.id == WebsiteBinding.website_account_id)
            & (WebsiteAccount.ledger_id == WebsiteBinding.ledger_id),
        )
        .join(
            Website,
            (Website.id == WebsiteAccount.website_id)
            & (Website.ledger_id == WebsiteAccount.ledger_id),
        )
        .where(WebsiteBinding.ends_at.is_(None))
    ).all()
    bindings = [binding for binding, _, _ in linked]
    plans = session.scalars(affected(ExpensePlan, ledger, tool)).all()
    drafts = session.scalars(
        affected(ExpenseDraft, ledger, tool).where(ExpenseDraft.status == "pending")
    ).all()
    changes = session.scalars(
        select(PaymentToolChange)
        .where(PaymentToolChange.ledger_id == ledger, PaymentToolChange.payment_tool_id == tool)
        .order_by(PaymentToolChange.version.desc())
    ).all()
    history = [
        PaymentToolChangeView(
            id=row.id,
            status=row.status,
            changed_at=row.changed_at,
            replacement_tool_id=row.replacement_tool_id,
            reason=private_fields.decrypt(
                row.reason_ciphertext, row.__tablename__, "reason", ledger, row.id
            ),
        )
        for row in changes
    ]
    # Include row versions as well as membership. The same count can hide a changed plan.
    due_counts = {row.id: pending_due_count(row, today) for row in plans}
    explicit = changes[0].status if changes else "active"
    expiry = expires_on(account)
    effective = effective_tool_status(explicit, expiry, today)
    inputs = [
        effective,
        str(tool),
        account.version,
        str(changes[0].id) if changes else None,
        [
            (str(binding.id), account_version, site_version)
            for binding, account_version, site_version in linked
        ],
        [(str(row.id), row.version, due_counts[row.id]) for row in plans],
        [(str(row.id), row.version) for row in drafts],
    ]
    preview = hashlib.sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()
    subs = [
        AffectedSubscription(
            id=row.id,
            ledger_id=row.ledger_id,
            title=row.title,
            status=row.status,
            version=row.version,
            overdue_drafts=due_counts[row.id],
        )
        for row in plans
    ]
    view = PaymentToolImpact(
        ledger_id=ledger,
        payment_tool_id=tool,
        status=effective,
        expires_on=expiry,
        naturally_expired=effective != explicit,
        history=history,
        preview_token=preview,
        bindings=[AffectedBinding.model_validate(row, from_attributes=True) for row in bindings],
        active_subscriptions=[sub for sub in subs if sub.status == "active"],
        preserved_subscriptions=[sub for sub in subs if sub.status != "active"],
        pending_drafts=[AffectedDraft.model_validate(row, from_attributes=True) for row in drafts],
    )
    return view, bindings, [row for row in plans if row.status == "active"]


class PaymentToolService(LedgerService):
    def summaries(self, owner, ledger, limit, offset):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            today = utc_today()
            latest = latest_state_query(Account.ledger_id, Account.id).scalar_subquery()
            rows = session.execute(
                select(Account, latest)
                .options(
                    load_only(
                        Account.id,
                        Account.ledger_id,
                        Account.kind,
                        Account.details,
                        Account.details_ciphertext,
                    )
                )
                .where(
                    Account.ledger_id == ledger,
                    Account.account_class == "money",
                    Account.archived.is_(False),
                )
                .order_by(Account.id)
                .limit(limit)
                .offset(offset)
            )
            return [
                PaymentToolSummary(
                    ledger_id=ledger,
                    payment_tool_id=row.id,
                    status=effective_tool_status(state or "active", expires_on(row), today),
                )
                for row, state in rows
            ]

    def preview(self, owner, ledger, tool):
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            return impact(session, ledger, tool, utc_today())[0]

    def change(self, owner, ledger, tool, payload):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger)
            today = utc_today()
            view, bindings, plans = impact(session, ledger, tool, today)
            beneficiaries = (
                {row.ledger_id for row in [*bindings, *plans]}
                if payload.replacement_tool_id
                else set()
            )
            # The global write lock fixed the preview set. Lock every affected ledger in order
            # before locking any of its entities.
            require_pair(session, owner, ledger, ledger, *beneficiaries)
            if view.preview_token != payload.preview_token:
                raise LedgerError(
                    "impact_changed", 409, "Review the updated impact before confirming."
                )
            if view.status == "closed":
                raise LedgerError("payment_tool_closed", 409, "This payment tool was closed.")
            if payload.status == "active" and view.expires_on and today > view.expires_on:
                raise LedgerError(
                    "card_expired", 409, "Check the card's expiry before reactivating."
                )
            if payload.status == "active" and payload.replacement_tool_id:
                raise LedgerError(
                    "invalid_replacement", 422, "Retire the old tool when replacing it."
                )
            if payload.status == view.status and not payload.replacement_tool_id:
                return view
            if (
                payload.status in ("disabled", "closed")
                and (bindings or plans)
                and not payload.replacement_tool_id
            ):
                raise LedgerError(
                    "payment_tool_replacement_required",
                    409,
                    "Replace the tool or explicitly remove its active links first.",
                )
            private_fields.verify_storage_key(session)
            now = session.scalar(select(func.clock_timestamp()))
            if (replacement := payload.replacement_tool_id) is not None:
                if replacement == tool:
                    raise LedgerError(
                        "invalid_replacement", 422, "Choose a different payment tool."
                    )
                require_tool(session, owner, ledger, replacement)
                for row in plans:
                    settle_due_plan(session, row, today)
                    if row.status == "active":
                        row.payment_tool_id = replacement
                    row.version += 1
                    if row.status == "active" and row.booked_asset_id is not None:
                        asset = session.get(AccountAsset, (replacement, row.booked_asset_id))
                        if asset is None or asset.ledger_id != ledger or not asset.enabled:
                            raise LedgerError(
                                "replacement_asset_unavailable",
                                409,
                                "Enable all subscription currencies on the replacement.",
                            )
                for row in bindings:
                    site_account = scoped(
                        session, WebsiteAccount, row.ledger_id, row.website_account_id
                    )
                    replace_binding(session, owner, site_account, row, ledger, replacement, now)
            record = PaymentToolChange(
                id=uuid4(),
                ledger_id=ledger,
                payment_tool_id=tool,
                status=payload.status,
                replacement_tool_id=payload.replacement_tool_id,
                changed_at=now,
                version=len(view.history) + 1,
            )
            record.reason_ciphertext = private_fields.encrypt(
                payload.reason, record.__tablename__, "reason", ledger, record.id
            )
            session.add(record)
            session.flush()
            return impact(session, ledger, tool, utc_today())[0]
