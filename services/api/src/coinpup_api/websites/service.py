"""Website profiles and bindings. Authenticated encryption binds data to its ledger and row."""

import json
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

from sqlalchemy import func, select

from coinpup_api import private_fields
from coinpup_api.ledger.models import Account, Entity, Ledger
from coinpup_api.ledger.service import LedgerError, LedgerService, _not_found, _page, _version
from coinpup_api.settlement.models import InterledgerPreference
from coinpup_api.websites.models import PaymentToolChange, Website, WebsiteAccount, WebsiteBinding
from coinpup_api.websites.schemas import WebsiteAccountView, WebsiteBindingView, WebsiteView
from coinpup_api.websites.tool_state import effective_tool_status, expires_on, require_active_tool


def scoped(session, model, ledger_id, record_id):
    row = session.scalar(select(model).where(model.id == record_id, model.ledger_id == ledger_id))
    if row is None:
        raise _not_found()
    return row


def current_binding(session, ledger_id, account_id):
    return session.scalar(
        select(WebsiteBinding).where(
            WebsiteBinding.ledger_id == ledger_id,
            WebsiteBinding.website_account_id == account_id,
            WebsiteBinding.ends_at.is_(None),
        )
    )


def active_website_account(session, ledger_id, account_id):
    account = scoped(session, WebsiteAccount, ledger_id, account_id)
    site = scoped(session, Website, ledger_id, account.website_id)
    if account.status != "active" or site.archived:
        raise LedgerError("website_account_inactive", 409, "Choose an active website account.")
    return account


def require_pair(session, owner, beneficiary_ledger_id, payer_ledger_id, *additional_ledgers):
    ids = {beneficiary_ledger_id, payer_ledger_id, *additional_ledgers}
    records = session.scalars(
        select(Ledger)
        .where(Ledger.id.in_(ids), Ledger.owner_id == owner)
        .order_by(Ledger.id)
        .with_for_update()
    ).all()
    if len(records) != len(ids):
        raise _not_found()
    entities = session.scalars(
        select(Entity)
        .where(Entity.owner_id == owner, Entity.id.in_([row.entity_id for row in records]))
        .order_by(Entity.id)
        .with_for_update()
    ).all()
    if len(entities) != len(ids):
        raise _not_found()
    if any(row.archived for row in entities):
        raise LedgerError("entity_archived", 409, "Restore the entity before changing its ledger.")
    if len(ids) > 1:
        setting = session.get(InterledgerPreference, owner)
        if setting is None or not setting.enabled:
            raise LedgerError("interledger_disabled", 409, "Enable interledger advances first.")


def _payment_tool(session, owner, payer_ledger_id, payment_tool_id):
    account = session.scalar(
        select(Account)
        .join(Ledger, Ledger.id == Account.ledger_id)
        .where(
            Account.id == payment_tool_id,
            Account.ledger_id == payer_ledger_id,
            Account.account_class == "money",
            Ledger.owner_id == owner,
        )
    )
    if account is None:
        raise _not_found()
    if account.archived:
        raise LedgerError("account_archived", 409, "Choose an active payment tool.")
    return account


def require_tool(session, owner, payer_ledger_id, payment_tool_id, transaction_date=None):
    account = _payment_tool(session, owner, payer_ledger_id, payment_tool_id)
    require_active_tool(
        session, payer_ledger_id, payment_tool_id, transaction_date, account=account
    )
    return account


def require_charge_tool(
    session, owner, payer_ledger_id, payment_tool_id, transaction_date, *, snapshot=False
):
    """A frozen draft may document an earlier actual charge to its original tool."""
    if not snapshot or transaction_date > datetime.now(UTC).date():
        return require_tool(session, owner, payer_ledger_id, payment_tool_id, transaction_date)
    account = _payment_tool(session, owner, payer_ledger_id, payment_tool_id)
    if effective_tool_status("active", expires_on(account), transaction_date) == "expired":
        raise LedgerError(
            "payment_tool_inactive", 409, "The card had expired before the charge date."
        )
    start = datetime.combine(transaction_date, time.min, tzinfo=UTC)
    events = select(PaymentToolChange.status).where(
        PaymentToolChange.ledger_id == payer_ledger_id,
        PaymentToolChange.payment_tool_id == payment_tool_id,
    )
    prior = session.scalar(
        events.where(PaymentToolChange.changed_at <= start)
        .order_by(PaymentToolChange.version.desc())
        .limit(1)
    )
    if prior in (None, "active"):
        return account
    active = session.scalar(
        events.where(
            PaymentToolChange.changed_at >= start,
            PaymentToolChange.changed_at < start + timedelta(days=1),
            PaymentToolChange.status == "active",
        ).limit(1)
    )
    if active is None:
        raise LedgerError(
            "payment_tool_inactive", 409, "The payment tool was inactive on the charge date."
        )
    return account


def replace_binding(session, owner, account, current, payer_ledger, tool, now):
    if current is not None:
        current.ends_at = now
        session.flush()  # Release the unique open interval before creating its successor.
    if tool is not None:
        session.add(
            WebsiteBinding(
                id=uuid4(),
                owner_id=owner,
                ledger_id=account.ledger_id,
                website_account_id=account.id,
                payer_ledger_id=payer_ledger,
                payment_tool_id=tool,
                starts_at=now,
            )
        )
    account.version += 1
    session.flush()


def profile(row):
    return json.loads(
        private_fields.decrypt(
            row.profile_ciphertext, row.__tablename__, "profile", row.ledger_id, row.id
        )
    )


def save_profile(row, value):
    row.profile_ciphertext = private_fields.encrypt(
        json.dumps(value, ensure_ascii=False), row.__tablename__, "profile", row.ledger_id, row.id
    )


def site_view(row):
    return WebsiteView(
        id=row.id,
        ledger_id=row.ledger_id,
        name=row.name,
        archived=row.archived,
        version=row.version,
        **profile(row),
    )


def account_view(row, current):
    return WebsiteAccountView(
        id=row.id,
        ledger_id=row.ledger_id,
        website_id=row.website_id,
        status=row.status,
        version=row.version,
        **profile(row),
        current_binding=WebsiteBindingView.model_validate(current) if current else None,
    )


class WebsiteService(LedgerService):
    def websites(self, owner, ledger, limit=100, offset=0):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            return [
                site_view(row)
                for row in session.scalars(
                    select(Website)
                    .where(Website.ledger_id == ledger)
                    .order_by(Website.name, Website.id)
                    .limit(limit)
                    .offset(offset)
                )
            ]

    def save_website(self, owner, ledger, payload, record=None):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger, write=True)
            private_fields.verify_storage_key(session)
            if record is None:
                row = Website(id=payload.id or uuid4(), ledger_id=ledger, version=1)
                session.add(row)
            else:
                row = scoped(session, Website, ledger, record)
                _version(row, payload.expected_version)
                row.version += 1
            row.name, row.archived = payload.name, payload.archived
            save_profile(row, {"url": payload.url, "note": payload.note})
            session.flush()
            return site_view(row)

    def accounts(self, owner, ledger, limit=100, offset=0):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            return [
                account_view(row, current)
                for row, current in session.execute(
                    select(WebsiteAccount, WebsiteBinding)
                    .outerjoin(
                        WebsiteBinding,
                        (WebsiteBinding.website_account_id == WebsiteAccount.id)
                        & (WebsiteBinding.ledger_id == WebsiteAccount.ledger_id)
                        & WebsiteBinding.ends_at.is_(None),
                    )
                    .where(WebsiteAccount.ledger_id == ledger)
                    .order_by(WebsiteAccount.id)
                    .limit(limit)
                    .offset(offset)
                )
            ]

    def save_account(self, owner, ledger, payload, record=None):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger, write=True)
            private_fields.verify_storage_key(session)
            if record is None:
                site = scoped(session, Website, ledger, payload.website_id)
                if site.archived:
                    raise LedgerError("website_archived", 409, "Choose an active website.")
                row = WebsiteAccount(
                    id=payload.id or uuid4(), ledger_id=ledger, website_id=site.id, version=1
                )
                session.add(row)
            else:
                row = scoped(session, WebsiteAccount, ledger, record)
                _version(row, payload.expected_version)
                if row.website_id != payload.website_id:
                    raise LedgerError(
                        "website_identity_fixed",
                        409,
                        "Create a separate account for another website.",
                    )
                row.version += 1
            row.status = payload.status
            save_profile(row, {"identifier": payload.identifier, "note": payload.note})
            session.flush()
            return account_view(row, current_binding(session, ledger, row.id))

    def delete(self, owner, ledger, model, record, expected_version):
        with self._transaction(owner, write=True, read_committed=True) as session:
            self._ledger(session, owner, ledger, write=True)
            row = scoped(session, model, ledger, record)
            _version(row, expected_version)
            session.delete(row)
            session.flush()  # Every historical reference has a RESTRICT foreign key.
            return {"id": record}

    def bindings(self, owner, ledger, record, limit=100, offset=0):
        _page(limit, offset)
        with self._transaction(owner, read_only=True) as session:
            self._ledger(session, owner, ledger)
            scoped(session, WebsiteAccount, ledger, record)
            return [
                WebsiteBindingView.model_validate(row)
                for row in session.scalars(
                    select(WebsiteBinding)
                    .where(
                        WebsiteBinding.ledger_id == ledger,
                        WebsiteBinding.website_account_id == record,
                    )
                    .order_by(WebsiteBinding.starts_at.desc(), WebsiteBinding.id)
                    .limit(limit)
                    .offset(offset)
                )
            ]

    def bind(self, owner, ledger, record, payload):
        with self._transaction(owner, write=True, read_committed=True) as session:
            require_pair(session, owner, ledger, payload.payer_ledger_id or ledger)
            if payload.payment_tool_id:
                row = active_website_account(session, ledger, record)
                require_tool(session, owner, payload.payer_ledger_id, payload.payment_tool_id)
            else:
                row = scoped(session, WebsiteAccount, ledger, record)
            _version(row, payload.expected_version)
            old = current_binding(session, ledger, record)
            if (old.payment_tool_id if old else None) != payload.payment_tool_id:
                replace_binding(
                    session,
                    owner,
                    row,
                    old,
                    payload.payer_ledger_id,
                    payload.payment_tool_id,
                    session.scalar(select(func.clock_timestamp())),
                )
            return account_view(row, current_binding(session, ledger, row.id))
