DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM expense_plans) OR EXISTS (SELECT 1 FROM expense_drafts)
        OR EXISTS (SELECT 1 FROM reminder_events WHERE event_kind='scheduled')
        OR EXISTS (SELECT 1 FROM change_log WHERE entity_type IN ('expense_drafts','expense_plans')) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Scheduled expense history exists',
            CONSTRAINT='ck_expense_history_downgrade';
    END IF;
END; $$;
DROP TABLE expense_card_clocks, expense_drafts, expense_plans;
DROP FUNCTION public.coinpup_guard_expense_snapshot();
ALTER TABLE reminder_events DROP CONSTRAINT ck_reminder_event_kind,
  ADD CONSTRAINT ck_reminder_event_kind CHECK (event_kind IN ('annual','tax','certificate'));
ALTER TABLE reminder_inbox_deliveries DROP CONSTRAINT ck_reminder_inbox_kind,
  ADD CONSTRAINT ck_reminder_inbox_kind CHECK (event_kind IN ('annual','tax','certificate'));
