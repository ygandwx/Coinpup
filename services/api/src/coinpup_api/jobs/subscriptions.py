"""Continuously catch up UTC schedules; no database migration or financial posting here."""

import argparse
import logging
import time

from coinpup_private_v1 import PrivateFieldError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from coinpup_api.config import Settings
from coinpup_api.database import Database
from coinpup_api.jobs.__main__ import _mail_transport
from coinpup_api.ledger.models import Entity, Ledger
from coinpup_api.ledger.service import LedgerError
from coinpup_api.private_fields import verify_storage_key
from coinpup_api.reminders.delivery_job import run_reminder_delivery
from coinpup_api.subscriptions.service import ExpenseService, utc_today

logger = logging.getLogger(__name__)


def run_subscriptions(engine, *, mail=None):
    service = ExpenseService(engine)
    with engine.connect() as connection:
        verify_storage_key(connection)
        scopes = connection.execute(
            select(Ledger.owner_id, Ledger.id)
            .join(Entity, Entity.id == Ledger.entity_id)
            .where(Entity.archived.is_(False))
            .order_by(Ledger.id)
        ).all()
    failures = 0
    for owner, ledger in scopes:
        try:
            service.tick(owner, ledger, utc_today())
            run_reminder_delivery(engine, owner, ledger=ledger, scheduled_only=True, **(mail or {}))
        except (SQLAlchemyError, LedgerError, ValueError, PrivateFieldError):
            failures += 1
            # SQL parameters and arbitrary user fields must not enter worker logs.
            logger.error("One ledger's expense schedule pass failed; the next pass will retry.")
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    settings = Settings()
    db = Database(settings)
    try:
        while True:
            try:
                mail = _mail_transport(settings)
            except ValueError:
                mail = {}
                logger.error("Email configuration is invalid. In-app reminders remain available.")
            try:
                failed = run_subscriptions(db.engine, mail=mail)
            except (SQLAlchemyError, LedgerError, ValueError, PrivateFieldError):
                failed = 1
                logger.error(
                    "Expense scheduling unavailable; verify migration and database access."
                )
            if args.once:
                return int(bool(failed))
            time.sleep(60)
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
