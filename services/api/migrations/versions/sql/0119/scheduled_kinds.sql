ALTER TABLE reminder_events DROP CONSTRAINT ck_reminder_event_kind,
  ADD CONSTRAINT ck_reminder_event_kind CHECK (event_kind IN ('annual','tax','certificate','scheduled'));
ALTER TABLE reminder_inbox_deliveries DROP CONSTRAINT ck_reminder_inbox_kind,
  ADD CONSTRAINT ck_reminder_inbox_kind CHECK (event_kind IN ('annual','tax','certificate','scheduled'));
