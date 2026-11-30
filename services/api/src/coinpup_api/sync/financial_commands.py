"""Execute established financial commands inside the enclosing device write."""

from coinpup_api.ledger.attached import AttachedWrite, invalid_transaction
from coinpup_api.ledger.posting import PostingService
from coinpup_api.ledger.revisions import RevisionService
from coinpup_api.sync.financial_push import (
    FrozenFinancialPush,
    PushCancellation,
    PushCorrection,
)
from coinpup_api.sync.locking import acquire_write_lock


class _AttachedPosting(AttachedWrite, PostingService):
    pass


class _AttachedRevision(AttachedWrite, RevisionService):
    pass


def apply_financial_push(session, owner_id, push: FrozenFinancialPush, key):
    """The caller commits the financial command, both receipts and any change notifications."""
    if not session.is_active or not session.in_transaction() or session.in_nested_transaction():
        raise invalid_transaction()
    acquire_write_lock(session)

    command = push.command
    with session.begin_nested() as savepoint:
        # On rejection, roll back just the original command before recording conflict evidence.
        # The outer transaction and ordered change lock are still held.
        if isinstance(command, (PushCorrection, PushCancellation)):
            revisions = _AttachedRevision(session, owner_id, push.ledger_id, savepoint)
            run = revisions.correct if isinstance(command, PushCorrection) else revisions.cancel
            return run(
                owner_id,
                push.ledger_id,
                push.operation_id,
                command.payload,
                key,
                raw_body=push.original_payload,
            )
        posting = _AttachedPosting(session, owner_id, push.ledger_id, savepoint)
        run = getattr(posting, f"post_{command.kind}")
        return run(owner_id, push.ledger_id, command.payload, key, raw_body=push.original_payload)
