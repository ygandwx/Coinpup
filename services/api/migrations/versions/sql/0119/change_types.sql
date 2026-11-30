ALTER TABLE public.change_log DROP CONSTRAINT ck_change_log_entity_type;
ALTER TABLE public.change_log ADD CONSTRAINT ck_change_log_entity_type CHECK (entity_type IN (
    'entities', 'ledgers', 'accounts', 'account_assets',
    'categories', 'assets', 'financial_operations', 'stored_files',
    'operation_file_links', 'ocr_jobs', 'ocr_drafts', 'ocr_confirmations',
    'business_parties', 'business_documents', 'business_document_lines', 'ledger_periods',
    'ledger_period_audits', 'ledger_period_receipts', 'business_projects', 'recurring_invoice_rules',
    'recurring_invoice_instances', 'reminder_events', 'reminder_event_revisions', 'reminder_delivery_configs',
    'reminder_delivery_revisions', 'business_confirmations', 'business_postings', 'business_payments',
    'business_allocations', 'business_allocation_lines', 'business_allocation_returns', 'business_allocation_return_lines',
    'business_refunds', 'business_refund_returns', 'business_credits', 'business_credit_lines',
    'business_credit_revisions', 'business_credit_revision_members', 'business_refund_revisions', 'business_refund_revision_returns',
    'business_return_revisions', 'business_return_revision_members', 'business_document_revisions', 'business_document_revision_lines',
    'business_document_accruals', 'business_invoice_profiles', 'business_invoice_reservations', 'business_invoice_completions',
    'interledger_settings', 'interledger_groups', 'manual_prices', 'reminder_email_deliveries',
    'reminder_email_evidence', 'quote_observations', 'reminder_inbox_deliveries', 'platform_transfers',
    'websites', 'website_accounts', 'website_bindings', 'payment_tool_changes',
    'expense_plans', 'expense_drafts', 'website_expense_records'
));
