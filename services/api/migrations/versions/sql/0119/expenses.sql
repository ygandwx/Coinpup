CREATE TABLE expense_plans (
	item_type VARCHAR(16) NOT NULL,
	anchor_date DATE NOT NULL,
	interval_months INTEGER NOT NULL,
	next_index INTEGER DEFAULT '0' NOT NULL,
	defer_until DATE,
	reminder_days INTEGER[] NOT NULL,
	auto_generate BOOLEAN NOT NULL,
	locale VARCHAR(2) NOT NULL,
	email_recipient VARCHAR(320),
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	owner_id UUID NOT NULL,
	version INTEGER DEFAULT '1' NOT NULL,
	title VARCHAR(160) NOT NULL,
	payer_ledger_id UUID NOT NULL,
	payment_tool_id UUID,
	website_account_id UUID,
	category_id UUID,
	category_kind VARCHAR(8) DEFAULT 'expense' NOT NULL,
	estimated_amount NUMERIC(38, 18),
	original_asset_id VARCHAR(200),
	booked_asset_id VARCHAR(200),
	status VARCHAR(16) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_expense_plans_ledger UNIQUE (id, ledger_id),
	CONSTRAINT fk_expense_plans_owner FOREIGN KEY(ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_payer FOREIGN KEY(payer_ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_tool FOREIGN KEY(payment_tool_id, payer_ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_website FOREIGN KEY(website_account_id, ledger_id) REFERENCES website_accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_category FOREIGN KEY(category_id, ledger_id, category_kind) REFERENCES categories (id, ledger_id, kind) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_original FOREIGN KEY(original_asset_id) REFERENCES assets (asset_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_plans_booked FOREIGN KEY(booked_asset_id) REFERENCES assets (asset_id) ON DELETE RESTRICT,
	CONSTRAINT ck_expense_plans_category CHECK (category_kind = 'expense'),
	CONSTRAINT ck_expense_plans_version CHECK (version > 0 AND btrim(title) <> ''),
	CONSTRAINT ck_expense_plans_amount CHECK (estimated_amount IS NULL OR (estimated_amount >= 0 AND original_asset_id IS NOT NULL)),
	CONSTRAINT ck_expense_plan_type CHECK (item_type IN ('server','domain','software','annual_review','address','secretary','other')),
	CONSTRAINT ck_expense_plan_calendar CHECK (interval_months BETWEEN 0 AND 120 AND next_index >= 0),
	CONSTRAINT ck_expense_plan_state CHECK (status IN ('active','paused','deferred','cancelled','finished') AND (status='deferred')=(defer_until IS NOT NULL)),
	CONSTRAINT ck_expense_plan_leads CHECK (cardinality(reminder_days) BETWEEN 1 AND 366 AND 0 <= ALL(reminder_days) AND 365 >= ALL(reminder_days)),
	CONSTRAINT ck_expense_plan_locale CHECK (locale IN ('en','zh'))
);

CREATE TABLE expense_drafts (
	plan_id UUID NOT NULL,
	due_date DATE NOT NULL,
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	owner_id UUID NOT NULL,
	version INTEGER DEFAULT '1' NOT NULL,
	title VARCHAR(160) NOT NULL,
	payer_ledger_id UUID NOT NULL,
	payment_tool_id UUID,
	website_account_id UUID,
	category_id UUID,
	category_kind VARCHAR(8) DEFAULT 'expense' NOT NULL,
	estimated_amount NUMERIC(38, 18),
	original_asset_id VARCHAR(200),
	booked_asset_id VARCHAR(200),
	status VARCHAR(16) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_expense_drafts_ledger UNIQUE (id, ledger_id),
	CONSTRAINT fk_expense_drafts_owner FOREIGN KEY(ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_payer FOREIGN KEY(payer_ledger_id, owner_id) REFERENCES ledgers (id, owner_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_tool FOREIGN KEY(payment_tool_id, payer_ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_website FOREIGN KEY(website_account_id, ledger_id) REFERENCES website_accounts (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_category FOREIGN KEY(category_id, ledger_id, category_kind) REFERENCES categories (id, ledger_id, kind) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_original FOREIGN KEY(original_asset_id) REFERENCES assets (asset_id) ON DELETE RESTRICT,
	CONSTRAINT fk_expense_drafts_booked FOREIGN KEY(booked_asset_id) REFERENCES assets (asset_id) ON DELETE RESTRICT,
	CONSTRAINT ck_expense_drafts_category CHECK (category_kind = 'expense'),
	CONSTRAINT ck_expense_drafts_version CHECK (version > 0 AND btrim(title) <> ''),
	CONSTRAINT ck_expense_drafts_amount CHECK (estimated_amount IS NULL OR (estimated_amount >= 0 AND original_asset_id IS NOT NULL)),
	CONSTRAINT uq_expense_draft_due UNIQUE (plan_id, due_date),
	CONSTRAINT fk_expense_draft_plan FOREIGN KEY(plan_id, ledger_id) REFERENCES expense_plans (id, ledger_id) ON DELETE RESTRICT,
	CONSTRAINT ck_expense_draft_state CHECK (status IN ('pending','posted','not_charged'))
);

CREATE TABLE expense_card_clocks (
	id UUID NOT NULL,
	ledger_id UUID NOT NULL,
	scanned_through DATE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_expense_card_clock_tool FOREIGN KEY(id, ledger_id) REFERENCES accounts (id, ledger_id) ON DELETE RESTRICT
);

CREATE FUNCTION public.coinpup_guard_expense_snapshot() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF TG_OP='INSERT' AND NEW.version=1 AND NEW.status='pending' THEN RETURN NEW; END IF;
    IF TG_OP='UPDATE' AND OLD.status='pending' AND NEW.status IN ('posted','not_charged')
       AND NEW.version=OLD.version+1
       AND (to_jsonb(OLD)-ARRAY['status','version'])=(to_jsonb(NEW)-ARRAY['status','version']) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='An expense occurrence snapshot is immutable',
        CONSTRAINT='ck_expense_snapshot_immutable';
END; $$;

CREATE TRIGGER tr_expense_snapshot BEFORE INSERT OR UPDATE OR DELETE ON expense_drafts
    FOR EACH ROW EXECUTE FUNCTION public.coinpup_guard_expense_snapshot();
