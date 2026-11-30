CREATE TABLE websites (
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	name VARCHAR(160) NOT NULL,
	profile_ciphertext TEXT NOT NULL,
	archived BOOLEAN NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_websites_ledger UNIQUE (id, ledger_id),
	CONSTRAINT ck_websites_version_name CHECK (version > 0 AND btrim(name) <> ''),
	CONSTRAINT ck_websites_envelope CHECK (profile_ciphertext ~ '^v1[.][A-Za-z0-9_-]{1,32}[.][A-Za-z0-9+/]{38,}={0,2}$'),
	FOREIGN KEY(ledger_id) REFERENCES ledgers (id) ON DELETE RESTRICT
);

CREATE TABLE website_accounts (
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	website_id UUID NOT NULL,
	profile_ciphertext TEXT NOT NULL,
	status VARCHAR(10) NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_website_accounts_ledger UNIQUE (id, ledger_id),
	CONSTRAINT fk_website_accounts_site FOREIGN KEY(website_id, ledger_id) REFERENCES websites (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT ck_website_accounts_status_version CHECK (status IN ('active','suspended','archived') AND version > 0),
	CONSTRAINT ck_website_accounts_envelope CHECK (profile_ciphertext ~ '^v1[.][A-Za-z0-9_-]{1,32}[.][A-Za-z0-9+/]{38,}={0,2}$')
);

CREATE TABLE website_bindings (
	id UUID NOT NULL,
	owner_id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	website_account_id UUID NOT NULL,
	payer_ledger_id UUID NOT NULL,
	payment_tool_id UUID NOT NULL,
	starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
	ends_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT fk_website_bindings_website_account FOREIGN KEY(website_account_id, ledger_id) REFERENCES website_accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_website_bindings_payment_tool FOREIGN KEY(payment_tool_id, payer_ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_website_bindings_beneficiary FOREIGN KEY(ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT fk_website_bindings_payer FOREIGN KEY(payer_ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT ck_website_bindings_dates CHECK (ends_at IS NULL OR ends_at >= starts_at)
);
CREATE INDEX ix_website_bindings_tool ON website_bindings (payment_tool_id, payer_ledger_id);
CREATE UNIQUE INDEX uq_website_bindings_current ON website_bindings (website_account_id) WHERE ends_at IS NULL;

CREATE TABLE payment_tool_changes (
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	payment_tool_id UUID NOT NULL,
	replacement_tool_id UUID,
	status VARCHAR(10) NOT NULL,
	reason_ciphertext TEXT NOT NULL,
	changed_at TIMESTAMP WITH TIME ZONE NOT NULL,
	version INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_payment_tool_changes_version UNIQUE (payment_tool_id, version),
	CONSTRAINT fk_payment_tool_changes_tool FOREIGN KEY(payment_tool_id, ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_payment_tool_changes_replacement FOREIGN KEY(replacement_tool_id, ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT ck_payment_tool_changes_status_version CHECK (status IN ('active','frozen','lost','disabled','closed','expired') AND version > 0),
	CONSTRAINT ck_payment_tool_changes_distinct CHECK (replacement_tool_id IS NULL OR replacement_tool_id <> payment_tool_id),
	CONSTRAINT ck_payment_tool_changes_envelope CHECK (reason_ciphertext ~ '^v1[.][A-Za-z0-9_-]{1,32}[.][A-Za-z0-9+/]{38,}={0,2}$')
);

-- Keep historical intervals and state changes intact, including direct database writes.
CREATE FUNCTION public.coinpup_guard_website_binding() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.ends_at IS NULL AND NEW.ends_at IS NOT NULL
       AND to_jsonb(OLD) - 'ends_at' = to_jsonb(NEW) - 'ends_at' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' AND NEW.ends_at IS NULL AND NOT EXISTS (
        SELECT 1 FROM public.website_bindings prior
        WHERE prior.website_account_id = NEW.website_account_id
          AND (prior.ends_at IS NULL OR prior.ends_at > NEW.starts_at)
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Historical bindings cannot be rewritten';
END; $$;
CREATE TRIGGER tr_website_binding_history BEFORE INSERT OR UPDATE OR DELETE ON public.website_bindings
FOR EACH ROW EXECUTE FUNCTION public.coinpup_guard_website_binding();

CREATE FUNCTION public.coinpup_guard_payment_tool_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'INSERT' AND NEW.version = (SELECT coalesce(max(c.version), 0) + 1
        FROM public.payment_tool_changes c WHERE c.payment_tool_id = NEW.payment_tool_id)
    THEN RETURN NEW; END IF;
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Payment tool changes are append only';
END; $$;
CREATE TRIGGER tr_payment_tool_change_history BEFORE INSERT OR UPDATE OR DELETE ON public.payment_tool_changes
FOR EACH ROW EXECUTE FUNCTION public.coinpup_guard_payment_tool_change();

CREATE FUNCTION public.coinpup_guard_website_profile() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'INSERT' AND NEW.version = 1 AND NOT EXISTS (
        SELECT 1 FROM public.change_log WHERE entity_type = TG_TABLE_NAME AND entity_id = NEW.id::text
    ) THEN RETURN NEW; END IF;
    IF TG_OP = 'UPDATE' AND NEW.id = OLD.id AND NEW.ledger_id = OLD.ledger_id
       AND NEW.version = OLD.version + 1
       AND (to_jsonb(NEW)->'website_id' IS NOT DISTINCT FROM to_jsonb(OLD)->'website_id')
    THEN RETURN NEW; END IF;
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'Website profile identity or version conflict';
END; $$;
CREATE TRIGGER tr_website_profile_guard BEFORE INSERT OR UPDATE ON public.websites
FOR EACH ROW EXECUTE FUNCTION public.coinpup_guard_website_profile();
CREATE TRIGGER tr_website_account_profile_guard BEFORE INSERT OR UPDATE ON public.website_accounts
FOR EACH ROW EXECUTE FUNCTION public.coinpup_guard_website_profile();

CREATE FUNCTION public.coinpup_notify_website_profile() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE rec jsonb; rev integer; action text := 'upsert'; old_archived boolean; new_archived boolean;
BEGIN
    PERFORM pg_advisory_xact_lock(18945999704708432);
    rec := CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
    rev := coalesce((rec->>'version')::integer, CASE WHEN TG_OP='INSERT' THEN 1 ELSE 2 END);
    IF TG_TABLE_NAME = 'payment_tool_changes' THEN rev := 1; END IF;
    IF TG_OP = 'DELETE' THEN
        rev := rev + 1;
        action := 'cancel';
    ELSIF TG_TABLE_NAME IN ('websites', 'website_accounts') THEN
        old_archived := coalesce((to_jsonb(OLD)->>'archived')::boolean, to_jsonb(OLD)->>'status' = 'archived', false);
        new_archived := coalesce((rec->>'archived')::boolean, rec->>'status' = 'archived', false);
        IF new_archived AND NOT old_archived THEN action := 'archive';
        ELSIF old_archived AND NOT new_archived THEN action := 'restore'; END IF;
    END IF;
    INSERT INTO public.change_log(owner_id, ledger_id, entity_type, entity_id, entity_version, change_kind)
      SELECT l.owner_id, l.id, TG_TABLE_NAME, rec->>'id', rev, action
      FROM public.ledgers l WHERE l.id=(rec->>'ledger_id')::uuid;
    RETURN NULL;
END; $$;
CREATE TRIGGER tr_websites_change AFTER INSERT OR UPDATE OR DELETE ON public.websites
FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_website_profile();
CREATE TRIGGER tr_website_accounts_change AFTER INSERT OR UPDATE OR DELETE ON public.website_accounts
FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_website_profile();
CREATE TRIGGER tr_website_bindings_change AFTER INSERT OR UPDATE ON public.website_bindings
FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_website_profile();
CREATE TRIGGER tr_payment_tool_changes_change AFTER INSERT ON public.payment_tool_changes
FOR EACH ROW EXECUTE FUNCTION public.coinpup_notify_website_profile();
