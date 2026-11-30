"""Join an authorized write without starting or committing another transaction."""

from contextlib import contextmanager

from coinpup_api.ledger.service import LedgerError


def invalid_transaction():
    return LedgerError("invalid_sync_transaction", 503, "The sync write is unavailable.")


class AttachedWrite:
    def __init__(self, session, owner_id, ledger_id, savepoint):
        super().__init__(session.get_bind())
        self._session = session
        self._owner_id = owner_id
        self._ledger_id = ledger_id
        self._transaction_root = session.get_transaction()
        self._savepoint = savepoint

    @contextmanager
    def _transaction(self, owner_id, *, write=False, read_only=False, read_committed=False):
        if (
            not write
            or read_only
            or owner_id != self._owner_id
            or not self._session.is_active
            or self._session.get_transaction() is not self._transaction_root
            or self._session.get_nested_transaction() is not self._savepoint
        ):
            raise invalid_transaction()
        yield self._session

    def _locked_ledger(self, session, owner_id, ledger_id):
        if (session, owner_id, ledger_id) != (self._session, self._owner_id, self._ledger_id):
            raise invalid_transaction()
        return super()._locked_ledger(session, owner_id, ledger_id)
