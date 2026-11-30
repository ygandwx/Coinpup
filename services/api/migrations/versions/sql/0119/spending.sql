CREATE TABLE website_expense_records (
    id UUID NOT NULL,
    owner_id UUID NOT NULL,
    ledger_id UUID NOT NULL,
    payer_ledger_id UUID NOT NULL,
    beneficiary_ledger_id UUID NOT NULL,
    website_id UUID,
    website_account_id UUID,
    draft_id UUID,
    payment_tool_id UUID NOT NULL,
    operation_id UUID NOT NULL,
    fee_operation_id UUID,
    transaction_date DATE NOT NULL,
    command_key VARCHAR(128) NOT NULL,
    request_hash VARCHAR(64) NOT NULL,
    receipt JSONB NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_web_expense_key UNIQUE (ledger_id, command_key),
    CONSTRAINT uq_web_expense_draft UNIQUE (draft_id),
    CONSTRAINT uq_web_expense_operation UNIQUE (operation_id),
    CONSTRAINT fk_web_expense_owner FOREIGN KEY(ledger_id, owner_id) REFERENCES ledgers (id, owner_id),
    CONSTRAINT fk_web_expense_payer FOREIGN KEY(payer_ledger_id, owner_id) REFERENCES ledgers (id, owner_id),
    CONSTRAINT fk_web_expense_beneficiary FOREIGN KEY(beneficiary_ledger_id, owner_id) REFERENCES ledgers (id, owner_id),
    CONSTRAINT fk_web_expense_site FOREIGN KEY(website_id, ledger_id) REFERENCES websites (id, ledger_id),
    CONSTRAINT fk_web_expense_site_account FOREIGN KEY(website_account_id, ledger_id) REFERENCES website_accounts (id, ledger_id),
    CONSTRAINT fk_web_expense_draft FOREIGN KEY(draft_id, ledger_id) REFERENCES expense_drafts (id, ledger_id),
    CONSTRAINT fk_web_expense_tool FOREIGN KEY(payment_tool_id, payer_ledger_id) REFERENCES accounts (id, ledger_id),
    CONSTRAINT fk_web_expense_operation FOREIGN KEY(operation_id, beneficiary_ledger_id) REFERENCES financial_operations (id, ledger_id),
    CONSTRAINT fk_web_expense_fee_operation FOREIGN KEY(fee_operation_id, beneficiary_ledger_id) REFERENCES financial_operations (id, ledger_id),
    CONSTRAINT ck_web_expense_source CHECK (website_account_id IS NOT NULL OR draft_id IS NOT NULL),
    CONSTRAINT ck_web_expense_site CHECK ((website_account_id IS NULL) = (website_id IS NULL)),
    CONSTRAINT ck_web_expense_receipt CHECK (request_hash ~ '^[0-9a-f]{64}$' AND jsonb_typeof(receipt) = 'object')
);
CREATE INDEX ix_web_expense_history ON website_expense_records (ledger_id, transaction_date, id);

CREATE FUNCTION public.coinpup_web_expense_evidence() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
    IF TG_OP != 'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Posted expense evidence is permanent',
            CONSTRAINT='ck_web_expense_immutable';
    END IF;
    PERFORM pg_advisory_xact_lock(18945999704708432);
    INSERT INTO public.change_log(owner_id, ledger_id, entity_type, entity_id, entity_version, change_kind)
        VALUES (NEW.owner_id, NEW.ledger_id, TG_TABLE_NAME, NEW.id::text, 1, 'upsert');
    RETURN NEW;
END; $$;
CREATE TRIGGER tr_website_expense_history AFTER INSERT OR UPDATE OR DELETE ON public.website_expense_records
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_web_expense_evidence();

-- A reviewed charge shares the ledger's original command-key namespace even when its
-- operations live on two other ledgers. Do not manufacture a journal on the source ledger.
CREATE FUNCTION public.coinpup_reserve_web_expense_key() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
    occupied boolean;
BEGIN
    PERFORM pg_advisory_xact_lock(18945999704708432);
    IF TG_TABLE_NAME = 'command_receipts' THEN
        SELECT EXISTS(SELECT 1 FROM public.website_expense_records
                      WHERE ledger_id=NEW.ledger_id AND command_key=NEW.key) INTO occupied;
    ELSE
        SELECT EXISTS(SELECT 1 FROM public.command_receipts
                      WHERE ledger_id=NEW.ledger_id AND key=NEW.command_key) INTO occupied;
    END IF;
    IF occupied THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Existing ledger command key',
            CONSTRAINT='ck_web_expense_command_key';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER tr_original_web_expense_key BEFORE INSERT ON public.command_receipts
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_reserve_web_expense_key();
CREATE TRIGGER tr_web_expense_original_key BEFORE INSERT ON public.website_expense_records
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_reserve_web_expense_key();
