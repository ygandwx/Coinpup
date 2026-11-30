-- The sync feed carries identities and state transitions only.
CREATE FUNCTION public.coinpup_notify_expense_schedule() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(18945999704708432);
    INSERT INTO public.change_log(owner_id, ledger_id, entity_type, entity_id, entity_version, change_kind)
        VALUES (NEW.owner_id, NEW.ledger_id, TG_TABLE_NAME, NEW.id::text, NEW.version,
                CASE WHEN NEW.status='cancelled' THEN 'cancel' ELSE 'upsert' END);
    RETURN NEW;
END; $$;
CREATE TRIGGER tr_expense_plans_change AFTER INSERT OR UPDATE ON public.expense_plans
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_expense_schedule();
CREATE TRIGGER tr_expense_drafts_change AFTER INSERT OR UPDATE ON public.expense_drafts
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_expense_schedule();

-- Either side of a confirmation may be inserted first. Validate the final transaction state.
CREATE FUNCTION public.coinpup_match_posted_draft() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
    target uuid;
BEGIN
    IF TG_TABLE_NAME = 'expense_drafts' THEN
        target := NEW.id;
    ELSE
        target := NEW.draft_id;
    END IF;
    IF target IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.expense_drafts d
        WHERE d.id=target AND (d.status='posted') <> EXISTS (
            SELECT 1 FROM public.website_expense_records r WHERE r.draft_id=d.id
        )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Draft and posting must agree',
            CONSTRAINT='ck_web_expense_draft_receipt';
    END IF;
    RETURN NEW;
END; $$;
CREATE CONSTRAINT TRIGGER tr_expense_draft_receipt AFTER INSERT OR UPDATE ON public.expense_drafts
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.coinpup_match_posted_draft();
CREATE CONSTRAINT TRIGGER tr_expense_receipt_draft AFTER INSERT ON public.website_expense_records
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.coinpup_match_posted_draft();
