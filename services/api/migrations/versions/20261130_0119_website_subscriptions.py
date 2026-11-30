"""Merchant accounts, payment-tool changes and reviewable scheduled charges."""

from pathlib import Path

from alembic import op

revision = "20261130_0119"
down_revision = "20261128_0118"
branch_labels = None
depends_on = None
_SQL = Path(__file__).with_name("sql") / "0119"


def _apply(*names):
    for name in names:
        op.execute((_SQL / name).read_text(encoding="utf-8"))


def upgrade():
    op.execute("SELECT pg_advisory_xact_lock(18945999704708432)")
    _apply(
        "change_types.sql",
        "websites.sql",
        "expenses.sql",
        "scheduled_kinds.sql",
        "spending.sql",
        "schedule_changes.sql",
    )


def downgrade():
    op.execute("SELECT pg_advisory_xact_lock(18945999704708432)")
    op.execute("""
        LOCK TABLE public.website_expense_records, public.expense_plans, public.expense_drafts,
            public.expense_card_clocks, public.websites, public.website_accounts,
            public.website_bindings, public.payment_tool_changes IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.website_expense_records)
                OR EXISTS (SELECT 1 FROM public.expense_card_clocks)
                OR EXISTS (SELECT 1 FROM public.change_log WHERE entity_type IN (
                    'websites','website_accounts','website_bindings','payment_tool_changes',
                    'expense_plans','expense_drafts','website_expense_records'))
            THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Website or schedule history exists',
                    CONSTRAINT='ck_website_subscriptions_downgrade';
            END IF;
        END; $$;
        DROP TRIGGER tr_original_web_expense_key ON public.command_receipts;
        DROP TABLE public.website_expense_records;
        DROP FUNCTION public.coinpup_reserve_web_expense_key();
        DROP FUNCTION public.coinpup_web_expense_evidence();
    """)
    _apply("expenses_down.sql", "websites_down.sql", "previous_types.sql")
    op.execute("DROP FUNCTION public.coinpup_notify_expense_schedule()")
    op.execute("DROP FUNCTION public.coinpup_match_posted_draft()")
