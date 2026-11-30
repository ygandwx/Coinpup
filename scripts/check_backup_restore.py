"""Opt-in CI exercise. Both URLs must point to disposable test databases; never drops a DB."""

import os
import secrets
import sys
import tempfile
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg
from _database_archive import ArchiveError, read_target, require_posix, run_tool, tool_environment
from backup_database import backup_database
from psycopg import sql
from restore_database import restore_database


def fictional_pan():
    from coinpup_api.ledger.card_details import valid_card_number

    prefix = "000000" + f"{secrets.randbelow(10**9):09d}"
    return next(prefix + digit for digit in "0123456789" if valid_card_number(prefix + digit))


def verify_archive_privacy(archive, target, canaries):
    """Scan the expanded SQL, including COPY rows, without logging any matched value."""
    with (
        tool_environment(target) as environment,
        (archive / "database.dump").open("rb") as dump,
        tempfile.TemporaryFile() as expanded,
    ):
        run_tool(["pg_restore", "--file=-"], environment=environment, stdin=dump, stdout=expanded)
        expanded.seek(0)
        markers = [value.encode("ascii") for value in canaries]
        if any(marker in line for line in expanded for marker in markers):
            raise ArchiveError("A private account fixture appeared in the expanded database dump.")


def snapshot(target):
    """Compare every application table without decoding precise JSON numbers as floats."""
    with target.connect() as connection:
        connection.execute("SET LOCAL TIME ZONE 'UTC'")
        tables = connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
            "AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_depend dependency "
            "WHERE dependency.classid = 'pg_catalog.pg_class'::regclass "
            "AND dependency.objid = to_regclass(format('%I.%I', table_schema, table_name)) "
            "AND dependency.deptype = 'e') ORDER BY table_name"
        ).fetchall()
        return {
            name: connection.execute(
                sql.SQL(
                    "SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text"
                ).format(sql.Identifier("public", name))
            ).fetchall()
            for (name,) in tables
        }


def change_state(engine, owner_id):
    """Read every delivered page, including its exact decimal cursor."""
    from coinpup_api.sync.service import ChangeService

    service, records, cursor = ChangeService(engine), [], "0"
    while True:
        page = service.list_changes(owner_id, after=cursor, limit=200)
        if not page.changes:
            if page.next_cursor != cursor:
                raise ArchiveError("An empty change page advanced the saved cursor.")
            return records, cursor
        records.extend(record.model_dump(mode="json") for record in page.changes)
        cursor = page.next_cursor


def change_sequence_state(target):
    """Identity is non-MVCC; compare its real state separately from visible rows."""
    with target.connect() as connection:
        sequence = connection.execute(
            "SELECT pg_get_serial_sequence('public.change_log', 'seq')"
        ).fetchone()[0]
        if sequence is None:
            raise ArchiveError("Restored change log has no identity sequence.")
        # PostgreSQL generated these identifiers; still quote each part independently.
        return connection.execute(
            sql.SQL("SELECT last_value, is_called FROM {}").format(
                sql.Identifier(*sequence.split("."))
            )
        ).fetchone()


def verify_change_continuation(engine, target, owner_id, ledger_id, expected):
    """After old restore assertions, make one real write only in the isolated target."""
    from coinpup_api.ledger.schemas import CategoryCreate
    from coinpup_api.ledger.service import LedgerService
    from coinpup_api.sync.service import ChangeService

    if change_state(engine, owner_id) != expected:
        raise ArchiveError("Restored change pages or saved cursor differ from their snapshot.")
    last_value, _called = change_sequence_state(target)
    visible_max = int(expected[1])
    if last_value < visible_max:
        raise ArchiveError("Restored identity is below a published change cursor.")
    category = LedgerService(engine).create_category(
        owner_id,
        ledger_id,
        CategoryCreate(name="Fictional restored cursor continuation", kind="expense"),
    )
    page = ChangeService(engine).list_changes(owner_id, after=expected[1])
    if (
        len(page.changes) != 1
        or page.changes[0].entity_type != "categories"
        or page.changes[0].entity_id != str(category.id)
        or int(page.changes[0].seq) <= max(last_value, visible_max)
        or page.next_cursor != page.changes[0].seq
    ):
        raise ArchiveError("A restored target did not continue above its saved identity/cursor.")


def create_structure_fixture(engine, owner_id, card_number):
    """Seed only explicitly fictional data through the same commands used by the API."""
    from coinpup_api.ledger.schemas import (
        AccountCreate,
        AccountUpdate,
        AssetCreate,
        CategoryCreate,
        CategoryUpdate,
        EntityCreate,
    )
    from coinpup_api.ledger.service import LedgerService

    service = LedgerService(engine)
    yen = service.create_asset(owner_id, AssetCreate(code="JPY", kind="fiat", scale=0))
    token = service.create_asset(
        owner_id,
        AssetCreate(
            code="USDC",
            kind="token",
            scale=6,
            network="fictional-backup-chain",
            token_reference="FictionalBackupToken",
        ),
    )
    personal = service.create_entity(
        owner_id,
        EntityCreate(
            kind="personal",
            name="Fictional backup personal",
            base_asset_id="USD",
            template_key="business_default",
            locale="en",
        ),
    )
    company = service.create_entity(
        owner_id,
        EntityCreate(
            kind="company",
            name="Fictional backup company",
            country_code="US",
            region_code="NM",
            company_type="llc",
            base_asset_id="USD",
            template_key="business_default",
            locale="en",
            details={"fixture_note": "Synthetic CI record; not a registered company"},
        ),
    )
    personal_account = service.create_account(
        owner_id,
        personal.ledger.id,
        AccountCreate(
            name="Fictional personal Wise", kind="wise", asset_ids=["USD", "EUR", yen.asset_id]
        ),
    )
    fx_account = service.create_account(
        owner_id,
        personal.ledger.id,
        AccountCreate(name="Fictional isolated FX account", kind="wise", asset_ids=["USD", "EUR"]),
    )
    btc_account = service.create_account(
        owner_id,
        personal.ledger.id,
        AccountCreate(name="Fictional isolated BTC account", kind="crypto", asset_ids=["BTC"]),
    )
    company_account = service.create_account(
        owner_id,
        company.ledger.id,
        AccountCreate(
            name="Fictional company account",
            kind="bank",
            asset_ids=["USD", "ETH", yen.asset_id, token.asset_id],
        ),
    )
    cash_account = service.create_account(
        owner_id,
        company.ledger.id,
        AccountCreate(name="Fictional company USD cash", kind="cash", asset_ids=["USD"]),
    )
    card_account = service.create_account(
        owner_id,
        company.ledger.id,
        AccountCreate(
            name="Fictional company credit card",
            kind="credit_card",
            asset_ids=["USD"],
            card_number=card_number,
            details={"expiry": "12/39"},
        ),
    )
    old_account = service.create_account(
        owner_id,
        company.ledger.id,
        AccountCreate(name="Fictional archived cash", kind="cash", asset_ids=[yen.asset_id]),
    )
    archived = service.update_account(
        owner_id,
        company.ledger.id,
        old_account.id,
        AccountUpdate(expected_version=old_account.version, archived=True),
    )
    original_categories = service.list_categories(owner_id, personal.ledger.id)
    parent = next(
        category
        for category in service.list_categories(owner_id, company.ledger.id)
        if category.kind == "expense"
    )
    renamed = service.update_category(
        owner_id,
        company.ledger.id,
        parent.id,
        CategoryUpdate(expected_version=parent.version, name="Fictional renamed expense"),
    )
    child = service.create_category(
        owner_id,
        company.ledger.id,
        CategoryCreate(name="Fictional child expense", kind="expense", parent_id=parent.id),
    )
    if (
        card_account.details != {"card_last_four": card_number[-4:], "expiry": "12/39"}
        or not card_account.has_card_number
        or card_number in card_account.model_dump_json()
    ):
        raise ArchiveError("CI card fixture did not yield a masked account response.")
    if (
        archived.version != old_account.version + 1
        or not archived.archived
        or renamed.version != parent.version + 1
        or child.parent_id != parent.id
        or service.list_categories(owner_id, personal.ledger.id) != original_categories
    ):
        raise ArchiveError("CI structure fixture did not preserve version or category isolation.")
    return {
        "personal": personal,
        "company": company,
        "personal_account": personal_account,
        "fx_account": fx_account,
        "btc_account": btc_account,
        "company_account": company_account,
        "cash_account": cash_account,
        "card_account": card_account,
        "archived_account": archived,
        "token_asset_id": token.asset_id,
    }


def structure_state(engine, owner_id):
    """Resolve restored references through business reads, including archived history."""
    from coinpup_api.ledger.service import LedgerService

    service = LedgerService(engine)

    def records(items, key="id"):
        return sorted((item.model_dump(mode="json") for item in items), key=lambda item: item[key])

    assets = service.list_assets(owner_id, include_disabled=True)
    entities = service.list_entities(owner_id, include_archived=True)
    asset_ids = {asset.asset_id for asset in assets}
    ledgers = {}
    for entity in entities:
        ledger = service.get_ledger(owner_id, entity.ledger.id)
        accounts = service.list_accounts(owner_id, ledger.id, include_archived=True)
        active_accounts = service.list_accounts(owner_id, ledger.id)
        categories = service.list_categories(owner_id, ledger.id, include_archived=True)
        category_ids = {category.id for category in categories}
        if (
            ledger != entity.ledger
            or ledger.entity_id != entity.id
            or ledger.base_asset_id not in asset_ids
            or any(
                account.ledger_id != ledger.id or not set(account.asset_ids) <= asset_ids
                for account in accounts
            )
            or {account.id for account in active_accounts}
            != {account.id for account in accounts if not account.archived}
            or any(
                category.ledger_id != ledger.id
                or (category.parent_id is not None and category.parent_id not in category_ids)
                for category in categories
            )
        ):
            raise ArchiveError("Original or restored business references could not be resolved.")
        ledgers[str(ledger.id)] = {
            "ledger": ledger.model_dump(mode="json"),
            "accounts": records(accounts),
            "active_accounts": records(active_accounts),
            "categories": records(categories),
        }
    if len(entities) != 2 or len(assets) != 11 or len(ledgers) != 2:
        raise ArchiveError("Original or restored structure fixture has unexpected record counts.")
    if sum(len(ledger["accounts"]) for ledger in ledgers.values()) != 10:
        raise ArchiveError("Original or restored multi-asset account fixture is incomplete.")
    return {
        "assets": records(assets, "asset_id"),
        "entities": records(entities),
        "ledgers": ledgers,
    }


def create_financial_fixture(engine, owner_id, structure):
    """Exercise exact quantities and separate recognition/payment dates before backup."""
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import ExpenseCreate, IncomeCreate, OpeningCreate
    from coinpup_api.ledger.schemas import AccountUpdate
    from coinpup_api.ledger.service import LedgerService

    service = PostingService(engine)
    personal = structure["personal"]
    company = structure["company"]
    personal_account = structure["personal_account"]
    company_account = structure["company_account"]
    for ledger_id, account_id, asset_id, quantity in (
        (personal.ledger.id, personal_account.id, "USD", "100.00"),
        (personal.ledger.id, personal_account.id, "EUR", "80.00"),
        (personal.ledger.id, structure["fx_account"].id, "USD", "1000.00"),
        (personal.ledger.id, structure["btc_account"].id, "BTC", "1.00000000"),
        (company.ledger.id, company_account.id, "USD", "1000.00"),
        (company.ledger.id, company_account.id, "ETH", "1.000000000000000001"),
        (company.ledger.id, company_account.id, structure["token_asset_id"], "12.345678"),
        (company.ledger.id, company_account.id, "JPY", "123"),
    ):
        service.post_opening(
            owner_id,
            ledger_id,
            OpeningCreate(
                account_id=account_id,
                asset_id=asset_id,
                amount=quantity,
                transaction_date=date(2026, 1, 1),
                description="Fictional backup opening",
            ),
            str(uuid4()),
        )
    categories = LedgerService(engine).list_categories(owner_id, personal.ledger.id)
    expenses = [category for category in categories if category.kind == "expense"]
    income = next(category for category in categories if category.kind == "income")
    request = ExpenseCreate(
        account_id=personal_account.id,
        asset_id="USD",
        amount="25.00",
        transaction_date=date(2026, 2, 1),
        recognition_date=date(2026, 1, 15),
        description="Fictional split expense paid after recognition",
        splits=[
            {"category_id": expenses[0].id, "amount": "10.00"},
            {"category_id": expenses[1].id, "amount": "15.00"},
        ],
    )
    key = str(uuid4())
    receipt = service.post_expense(owner_id, personal.ledger.id, request, key)
    service.post_income(
        owner_id,
        personal.ledger.id,
        IncomeCreate(
            account_id=personal_account.id,
            asset_id="EUR",
            amount="10.00",
            transaction_date=date(2026, 2, 2),
            recognition_date=date(2026, 1, 31),
            description="Fictional backup income",
            splits=[{"category_id": income.id, "amount": "10.00"}],
        ),
        str(uuid4()),
    )
    transfer = create_transfer_fixture(engine, owner_id, structure)
    fees = create_fee_fixture(engine, owner_id, structure)
    revisions = create_revision_fixture(engine, owner_id, structure)
    # History and accepted-command replay remain usable after the account is archived.
    LedgerService(engine).update_account(
        owner_id,
        personal.ledger.id,
        personal_account.id,
        AccountUpdate(expected_version=personal_account.version, archived=True),
    )
    expected_amounts = {
        (str(personal_account.id), "USD"): "75.00",
        (str(personal_account.id), "EUR"): "90.00",
        (str(structure["fx_account"].id), "USD"): "898.00",
        (str(structure["fx_account"].id), "EUR"): "90.00",
        (str(structure["btc_account"].id), "BTC"): "0.89999000",
        (str(company_account.id), "USD"): "700.00",
        (str(structure["cash_account"].id), "USD"): "200.00",
        (str(structure["card_account"].id), "USD"): "0.00",
        (str(company_account.id), "ETH"): "1.000000000000000001",
        (str(company_account.id), structure["token_asset_id"]): "12.345678",
        (str(company_account.id), "JPY"): "123",
    }
    expected_amounts.update(
        {
            (str(revisions["account_id"]), asset): amount
            for asset, amount in revisions["amounts"].items()
        }
    )
    state = financial_state(engine, owner_id, structure)
    amounts = {
        (balance["account_id"], balance["asset_id"]): balance["amount"]
        for balances in state.values()
        for balance in balances
    }
    if any(amounts.get(key) != amount for key, amount in expected_amounts.items()):
        raise ArchiveError("CI financial fixture balances do not match exact expected quantities.")
    if any(
        not balance["account_archived"]
        for balance in state[str(personal.ledger.id)]
        if balance["account_id"] == str(personal_account.id)
    ):
        raise ArchiveError("Archived account history lost its archive status.")
    if "fees" in receipt.model_dump(mode="json"):
        raise ArchiveError("A legacy fee-free expense receipt changed its serialized shape.")
    return {
        "ledger_id": personal.ledger.id,
        "request": request,
        "key": key,
        "receipt": receipt,
        "balances": state,
        "transfer": transfer,
        "fees": fees,
        "revisions": revisions,
    }


def create_fee_fixture(engine, owner_id, structure):
    """Keep fee examples on separate accounts so earlier balance cases remain unchanged."""
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import ExchangeCreate, ExpenseCreate
    from coinpup_api.ledger.service import LedgerService

    service = PostingService(engine)
    ledger_id = structure["personal"].ledger.id
    fx_account, btc_account = structure["fx_account"], structure["btc_account"]
    expenses = [
        category
        for category in LedgerService(engine).list_categories(owner_id, ledger_id)
        if category.kind == "expense"
    ]
    fx_fee = {
        "account_id": fx_account.id,
        "asset_id": "USD",
        "amount": "2.00",
        "category_id": expenses[0].id,
    }
    btc_fee = {
        "account_id": btc_account.id,
        "asset_id": "BTC",
        "amount": "0.00001000",
        "category_id": expenses[0].id,
    }
    exchange = ExchangeCreate(
        source_account_id=fx_account.id,
        source_asset_id="USD",
        source_amount="100.00",
        destination_account_id=fx_account.id,
        destination_asset_id="EUR",
        destination_amount="90.00",
        transaction_date=date(2026, 2, 5),
        description="Fictional same-account exchange with explicit fee",
        fees=[fx_fee],
    )
    payment = ExpenseCreate(
        account_id=btc_account.id,
        asset_id="BTC",
        amount="0.10000000",
        transaction_date=date(2026, 2, 6),
        recognition_date=date(2026, 2, 6),
        description="Fictional BTC purchase with network fee",
        splits=[{"category_id": expenses[1].id, "amount": "0.10000000"}],
        fees=[btc_fee],
    )
    fixtures = []
    for method, request, fee in (
        ("post_exchange", exchange, fx_fee),
        ("post_expense", payment, btc_fee),
    ):
        key = str(uuid4())
        receipt = getattr(service, method)(owner_id, ledger_id, request, key)
        expected_fee = {
            field: str(value) if field in {"account_id", "category_id"} else value
            for field, value in fee.items()
        }
        if receipt.model_dump(mode="json").get("fees") != [expected_fee]:
            raise ArchiveError("CI fee receipt does not preserve the separate exact fee.")
        if service.get_operation(owner_id, ledger_id, receipt.id).latest_posting != receipt:
            raise ArchiveError("CI principal/fee operation could not be read without changing it.")
        fixtures.append(
            {
                "method": method,
                "ledger_id": ledger_id,
                "request": request,
                "key": key,
                "receipt": receipt,
            }
        )
    if (
        fixtures[0]["receipt"].source_amount != "100.00"
        or fixtures[0]["receipt"].destination_amount != "90.00"
        or fixtures[1]["receipt"].amount != "0.10000000"
    ):
        raise ArchiveError("A fee changed its operation's original principal quantities.")
    return fixtures


def create_revision_fixture(engine, owner_id, structure):
    """Keep corrected and cancelled histories independent of earlier financial examples."""
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import (
        CancellationCreate,
        CorrectionCreate,
        ExchangeCreate,
        ExpenseCreate,
        OpeningCreate,
    )
    from coinpup_api.ledger.schemas import AccountCreate, AccountUpdate
    from coinpup_api.ledger.service import LedgerService

    service, management = PostingService(engine), LedgerService(engine)
    ledger_id = structure["personal"].ledger.id
    token = structure["token_asset_id"]
    account = management.create_account(
        owner_id,
        ledger_id,
        AccountCreate(
            name="Fictional isolated revision account",
            kind="wise",
            asset_ids=["USD", "EUR", "ETH", token],
        ),
    )
    expenses = [
        item for item in management.list_categories(owner_id, ledger_id) if item.kind == "expense"
    ]
    for asset, amount in [
        ("USD", "1000.00"),
        ("ETH", "1.000000000000000001"),
        (token, "12.345678"),
    ]:
        service.post_opening(
            owner_id,
            ledger_id,
            OpeningCreate(
                account_id=account.id,
                asset_id=asset,
                amount=amount,
                transaction_date=date(2026, 1, 1),
                description="Fictional revision opening",
            ),
            str(uuid4()),
        )
    expense = ExpenseCreate(
        account_id=account.id,
        asset_id="USD",
        amount="100.00",
        transaction_date=date(2026, 3, 1),
        recognition_date=date(2026, 2, 28),
        description="Fictional expense before correction",
        splits=[{"category_id": expenses[0].id, "amount": "100.00"}],
        fees=[
            {
                "account_id": account.id,
                "asset_id": "ETH",
                "amount": "0.000000000000000001",
                "category_id": expenses[1].id,
            }
        ],
    )
    exchange = ExchangeCreate(
        source_account_id=account.id,
        source_asset_id="USD",
        source_amount="50.00",
        destination_account_id=account.id,
        destination_asset_id="EUR",
        destination_amount="45.00",
        transaction_date=date(2026, 3, 2),
        description="Fictional exchange before cancellation",
        fees=[
            {
                "account_id": account.id,
                "asset_id": token,
                "amount": "0.100000",
                "category_id": expenses[1].id,
            }
        ],
    )
    replacements = [
        expense.model_dump(exclude={"id"})
        | {
            "kind": "expense",
            "amount": "120.00",
            "splits": [
                {"category_id": expenses[0].id, "amount": "80.00"},
                {"category_id": expenses[1].id, "amount": "40.00"},
            ],
            "fees": [expense.fees[0].model_dump() | {"amount": "0.000000000000000002"}],
        },
        exchange.model_dump(exclude={"id"})
        | {
            "kind": "exchange",
            "source_amount": "60.00",
            "destination_amount": "54.00",
            "fees": [exchange.fees[0].model_dump() | {"amount": "0.200000"}],
        },
    ]
    fixtures = []
    for method, request, replacement in zip(
        ["post_expense", "post_exchange"], [expense, exchange], replacements, strict=True
    ):
        key, correction_key = str(uuid4()), str(uuid4())
        original = getattr(service, method)(owner_id, ledger_id, request, key)
        correction = CorrectionCreate(
            expected_version=1,
            reason="Fictional correction for restore verification",
            replacement=replacement,
        )
        corrected = service.correct_operation(
            owner_id, ledger_id, original.id, correction, correction_key
        )
        if corrected.id != original.id or corrected.status != "active" or corrected.version != 2:
            raise ArchiveError("CI correction did not retain stable identity and advance state.")
        fixtures.append(
            {
                "method": method,
                "request": request,
                "key": key,
                "original": original,
                "correction": correction,
                "correction_key": correction_key,
                "corrected": corrected,
            }
        )
    management.update_account(
        owner_id, ledger_id, account.id, AccountUpdate(expected_version=1, archived=True)
    )
    cancelled = fixtures[1]
    cancelled["cancellation"] = CancellationCreate(
        expected_version=2, reason="Fictional cancellation after account archive"
    )
    cancelled["cancellation_key"] = str(uuid4())
    cancelled["cancelled"] = service.cancel_operation(
        owner_id,
        ledger_id,
        cancelled["original"].id,
        cancelled["cancellation"],
        cancelled["cancellation_key"],
    )
    for fixture in fixtures:
        fixture["state"] = service.get_operation(owner_id, ledger_id, fixture["original"].id)
        fixture["history"] = service.history(owner_id, ledger_id, fixture["original"].id)
        actions = ["create", "correct"] + (["cancel"] if "cancelled" in fixture else [])
        verify_revision_history(fixture["history"], actions)
    if (
        cancelled["state"].status != "cancelled"
        or cancelled["state"].version != 3
        or cancelled["state"].latest_posting != cancelled["corrected"].latest_posting
    ):
        raise ArchiveError("CI cancellation did not retain its last posting and terminal state.")
    return {
        "ledger_id": ledger_id,
        "account_id": account.id,
        "amounts": {
            "USD": "880.00",
            "EUR": "0.00",
            "ETH": "0.999999999999999999",
            token: "12.345678",
        },
        "operations": fixtures,
    }


def verify_revision_history(history, expected_actions):
    """Independently verify exact whole-journal reversals exposed by restored audit reads."""
    from decimal import Decimal

    if [item.action for item in history] != expected_actions or [
        item.version for item in history
    ] != list(range(1, len(history) + 1)):
        raise ArchiveError("Restored operation revision sequence is incomplete.")
    previous = None
    for entry in history:
        postings = [journal for journal in entry.journals if journal.kind == "posting"]
        reversals = [journal for journal in entry.journals if journal.kind == "reversal"]
        if len(postings) != (entry.action != "cancel") or len(reversals) != (
            entry.action != "create"
        ):
            raise ArchiveError("Restored operation revision has an invalid journal pair.")
        if reversals:
            reversal = reversals[0]
            if (
                previous is None
                or reversal.reverses_journal_id != previous.id
                or any(
                    getattr(reversal, field) != getattr(previous, field)
                    for field in ("transaction_date", "recognition_date", "description")
                )
            ):
                raise ArchiveError("Restored reversal does not preserve its source journal.")

            def rows(journal, reverse=False):
                return sorted(
                    (
                        line.line_no,
                        line.component_no,
                        line.role,
                        line.asset_id,
                        line.account_id,
                        line.category_id,
                        Decimal(line.amount).copy_negate() if reverse else Decimal(line.amount),
                    )
                    for line in journal.lines
                )

            if rows(reversal) != rows(previous, reverse=True):
                raise ArchiveError("Restored reversal changed or omitted principal/fee lines.")
        if postings:
            previous = postings[0]


def verify_restored_revisions(engine, owner_id, revisions):
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.service import LedgerError

    service = PostingService(engine)
    ledger_id = revisions["ledger_id"]
    all_states = {
        item.id: item for item in service.list_operations(owner_id, ledger_id, status="all")
    }
    active_ids = {item.id for item in service.list_operations(owner_id, ledger_id, status="active")}
    cancelled_ids = {
        item.id for item in service.list_operations(owner_id, ledger_id, status="cancelled")
    }
    for fixture in revisions["operations"]:
        operation_id = fixture["original"].id
        if (
            getattr(service, fixture["method"])(
                owner_id, ledger_id, fixture["request"], fixture["key"]
            )
            != fixture["original"]
        ):
            raise ArchiveError("Restored create replay changed a historical financial receipt.")
        corrected_replay = service.correct_operation(
            owner_id, ledger_id, operation_id, fixture["correction"], fixture["correction_key"]
        )
        if corrected_replay != fixture["corrected"]:
            raise ArchiveError(
                "Restored correction replay did not return its original state receipt."
            )
        if "cancelled" in fixture:
            cancelled_replay = service.cancel_operation(
                owner_id,
                ledger_id,
                operation_id,
                fixture["cancellation"],
                fixture["cancellation_key"],
            )
            if (
                cancelled_replay != fixture["cancelled"]
                or operation_id in active_ids
                or operation_id not in cancelled_ids
            ):
                raise ArchiveError(
                    "Restored cancellation replay or status filtering is inconsistent."
                )
            try:
                service.cancel_operation(
                    owner_id,
                    ledger_id,
                    operation_id,
                    fixture["cancellation"].model_copy(update={"expected_version": 3}),
                    str(uuid4()),
                )
            except LedgerError as error:
                if error.status != 409:
                    raise ArchiveError(
                        "Restored terminal cancellation returned an unexpected error."
                    ) from None
            else:
                raise ArchiveError("Restored cancelled operation accepted another state mutation.")
        elif operation_id not in active_ids or operation_id in cancelled_ids:
            raise ArchiveError("Restored active correction disappeared from the active list.")
        if (
            service.get_operation(owner_id, ledger_id, operation_id) != fixture["state"]
            or all_states.get(operation_id) != fixture["state"]
        ):
            raise ArchiveError("Restored replay changed the current operation state.")
        history = service.history(owner_id, ledger_id, operation_id)
        if history != fixture["history"]:
            raise ArchiveError("Restored revision audit no longer matches its original history.")
        verify_revision_history(history, [item.action for item in fixture["history"]])
        for entry in history:
            for journal in entry.journals:
                verify_sealed_journal(engine, journal.id, component_no=1)


def company_classification(engine, ledger_id):
    """Income/expense roles exclude opening equity and transferred principal."""
    from coinpup_api.ledger import Amount, get_asset
    from coinpup_api.ledger.models import JournalLine
    from sqlalchemy import func, select

    with engine.connect() as connection:
        totals = dict(
            connection.execute(
                select(JournalLine.role, func.sum(JournalLine.amount))
                .where(
                    JournalLine.ledger_id == ledger_id,
                    JournalLine.asset_id == "USD",
                    JournalLine.role.in_(["income", "expense"]),
                )
                .group_by(JournalLine.role)
            ).all()
        )
    return {
        role: Amount.from_decimal(totals[role], get_asset("USD")).to_string()
        if role in totals
        else "0.00"
        for role in ("income", "expense")
    }


def create_transfer_fixture(engine, owner_id, structure):
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import ExpenseCreate, TransferCreate
    from coinpup_api.ledger.schemas import AccountUpdate
    from coinpup_api.ledger.service import LedgerService

    service = PostingService(engine)
    ledger_id = structure["company"].ledger.id
    bank, cash, card = (
        structure["company_account"],
        structure["cash_account"],
        structure["card_account"],
    )
    request = TransferCreate(
        source_account_id=bank.id,
        destination_account_id=cash.id,
        asset_id="USD",
        amount="200.00",
        transaction_date=date(2026, 2, 1),
        description="Fictional bank to cash transfer",
    )
    key = str(uuid4())
    receipt = service.post_transfer(owner_id, ledger_id, request, key)
    expense_category = next(
        category
        for category in LedgerService(engine).list_categories(owner_id, ledger_id)
        if category.kind == "expense"
    )
    service.post_expense(
        owner_id,
        ledger_id,
        ExpenseCreate(
            account_id=card.id,
            asset_id="USD",
            amount="100.00",
            transaction_date=date(2026, 2, 3),
            recognition_date=date(2026, 2, 3),
            description="Fictional credit card purchase",
            splits=[{"category_id": expense_category.id, "amount": "100.00"}],
        ),
        str(uuid4()),
    )
    card_balances = service.balances(owner_id, ledger_id, account_id=card.id)
    if len(card_balances) != 1 or card_balances[0].amount != "-100.00":
        raise ArchiveError("Fictional card purchase did not create its signed liability position.")
    service.post_transfer(
        owner_id,
        ledger_id,
        TransferCreate(
            source_account_id=bank.id,
            destination_account_id=card.id,
            asset_id="USD",
            amount="100.00",
            transaction_date=date(2026, 2, 4),
            description="Fictional credit card repayment",
        ),
        str(uuid4()),
    )
    if company_classification(engine, ledger_id) != {"income": "0.00", "expense": "100.00"}:
        raise ArchiveError("Transfer or card repayment changed the expected income/expense total.")
    if service.get_operation(owner_id, ledger_id, receipt.id).latest_posting != receipt:
        raise ArchiveError(
            "Transfer could not be read with its original source/destination receipt."
        )
    if "fees" in receipt.model_dump(mode="json"):
        raise ArchiveError("A legacy fee-free transfer receipt changed its serialized shape.")
    # The saved receipt must still replay after its destination becomes archived.
    LedgerService(engine).update_account(
        owner_id,
        ledger_id,
        cash.id,
        AccountUpdate(expected_version=cash.version, archived=True),
    )
    return {"ledger_id": ledger_id, "request": request, "key": key, "receipt": receipt}


def financial_state(engine, owner_id, structure):
    from coinpup_api.ledger.posting import PostingService

    service = PostingService(engine)
    return {
        str(entity.ledger.id): sorted(
            (
                balance.model_dump(mode="json")
                for balance in service.balances(owner_id, entity.ledger.id)
            ),
            key=lambda balance: (balance["account_id"], balance["asset_id"]),
        )
        for entity in (structure["personal"], structure["company"])
    }


def create_platform_fixture(engine, owner_id, structure, marker):
    from coinpup_api.ledger.platform_transfer_schemas import (
        PlatformTransferCancel,
        PlatformTransferCreate,
    )
    from coinpup_api.ledger.platform_transfers import PlatformTransfers
    from coinpup_api.ledger.posting import PostingService
    from coinpup_api.ledger.posting_schemas import OpeningCreate
    from coinpup_api.ledger.schemas import AccountCreate, AssetCreate
    from coinpup_api.ledger.service import LedgerService

    source = structure["personal"].ledger.id
    destination = structure["company"].ledger.id
    directory = LedgerService(engine)
    custody = directory.create_asset(owner_id, AssetCreate(code="BTC", kind="custodial", scale=8))
    address = "bc1q" + "".join(
        secrets.choice("qpzry9x8gf2tvdw0s3jn54khce6mua7l") for _ in range(38)
    )
    email = f"{marker}@example.invalid"
    wallet = directory.create_account(
        owner_id,
        source,
        AccountCreate(
            name="Fictional restore wallet",
            kind="crypto",
            custody_mode="onchain",
            asset_ids=["BTC"],
            crypto_platform={"institution_id": "ledger", "uid": marker + "-uid"},
            crypto_assets=[
                {
                    "asset_id": "BTC",
                    "details": {
                        "network": "bitcoin",
                        "address": address,
                        "label": marker + "-label",
                    },
                }
            ],
        ),
    )
    platform = directory.create_account(
        owner_id,
        destination,
        AccountCreate(
            name="Fictional restore platform",
            kind="crypto",
            custody_mode="custodial",
            asset_ids=[custody.asset_id],
            crypto_platform={
                "institution_id": "binance",
                "email": email,
            },
            crypto_assets=[
                {
                    "asset_id": custody.asset_id,
                    "details": {"network": "bitcoin", "memo": marker + "-memo"},
                }
            ],
        ),
    )
    if (
        wallet.crypto_platform.institution_id != "ledger"
        or wallet.crypto_assets[0].details.address != address
        or platform.crypto_platform.email != email
        or platform.crypto_assets[0].details.memo != marker + "-memo"
    ):
        raise ArchiveError("CI crypto account fixture did not preserve typed per-asset details.")
    PostingService(engine).post_opening(
        owner_id,
        source,
        OpeningCreate(
            account_id=wallet.id,
            asset_id="BTC",
            amount="0.00000003",
            transaction_date=date(2026, 1, 1),
        ),
        str(uuid4()),
    )
    request = PlatformTransferCreate(
        kind="deposit",
        source_account_id=wallet.id,
        source_asset_id="BTC",
        destination_ledger_id=destination,
        destination_account_id=platform.id,
        destination_asset_id=custody.asset_id,
        amount="0.00000001",
        transaction_date=date(2026, 2, 1),
    )
    service = PlatformTransfers(engine)
    key = str(uuid4())
    receipt = service.create(owner_id, source, request, key)
    cancel = PlatformTransferCancel(expected_version=1, reason="Fictional recovery reversal")
    cancel_key = str(uuid4())
    cancellation = service.cancel(owner_id, source, receipt.id, cancel, cancel_key)
    return {
        "address": address,
        "source": source,
        "destination": destination,
        "request": request,
        "key": key,
        "receipt": receipt,
        "cancel": cancel,
        "cancel_key": cancel_key,
        "cancellation": cancellation,
        "detail": service.detail(owner_id, destination, receipt.id),
    }


def verify_restored_platform(engine, owner_id, fixture):
    from coinpup_api.ledger.platform_transfers import PlatformTransfers

    service = PlatformTransfers(engine)
    source = fixture["source"]
    receipt = fixture["receipt"]
    cancellation = fixture["cancellation"]
    if (
        service.create(owner_id, source, fixture["request"], fixture["key"]) != receipt
        or service.cancel(owner_id, source, receipt.id, fixture["cancel"], fixture["cancel_key"])
        != cancellation
        or service.detail(owner_id, fixture["destination"], receipt.id) != fixture["detail"]
    ):
        raise ArchiveError(
            "Restored platform transfer changed its bilateral detail or original receipts."
        )
    for operation in receipt.operations + cancellation.reversals:
        verify_sealed_journal(engine, operation.journal_id)


def verify_sealed_journal(engine, journal_id, component_no=None):
    """Try appending a balanced copy, then roll back regardless of the outcome."""
    from coinpup_api.ledger.models import JournalLine
    from sqlalchemy import insert, select, text
    from sqlalchemy.exc import IntegrityError

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            originals = (
                connection.execute(
                    select(JournalLine.__table__).where(JournalLine.journal_id == journal_id)
                )
                .mappings()
                .all()
            )
            if not originals:
                raise ArchiveError("CI sealed journal fixture has no lines.")
            highest_line = max(row["line_no"] for row in originals)
            if component_no is not None:
                originals = [row for row in originals if row["component_no"] == component_no]
            if len(originals) < 2:
                raise ArchiveError("CI sealed journal fixture has too few lines.")
            copies = [
                dict(row, id=uuid4(), line_no=highest_line + index)
                for index, row in enumerate(originals, start=1)
            ]
            try:
                connection.execute(insert(JournalLine), copies)
                # Trigger all deferred checks without committing the destructive probe.
                connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            except IntegrityError as error:
                if (
                    getattr(error.orig, "sqlstate", None) != "23514"
                    or getattr(getattr(error.orig, "diag", None), "constraint_name", None)
                    != "ck_journal_sealed"
                ):
                    raise ArchiveError(
                        "Restored journal rejected append for an unexpected reason."
                    ) from None
            else:
                raise ArchiveError("Restored sealed journal unexpectedly allowed new lines.")
        finally:
            transaction.rollback()


def create_website_fixture(engine, owner_id, structure, marker):
    """Use the normal encrypted directory and keep the subscriber's live binding."""
    from coinpup_api.websites.schemas import (
        WebsiteAccountCreate,
        WebsiteBindingChange,
        WebsiteCreate,
    )
    from coinpup_api.websites.service import WebsiteService

    service = WebsiteService(engine)
    ledger = structure["company"].ledger.id
    site = service.save_website(owner_id, ledger, WebsiteCreate(name="Fictional hosting"))
    account = service.save_account(
        owner_id,
        ledger,
        WebsiteAccountCreate(
            website_id=site.id, identifier=marker + "@example.invalid", note=marker
        ),
    )
    return service.bind(
        owner_id,
        ledger,
        account.id,
        WebsiteBindingChange(
            expected_version=account.version,
            payer_ledger_id=ledger,
            payment_tool_id=structure["card_account"].id,
        ),
    )


def check_backup_restore():
    require_posix()
    if os.environ.get("COINPUP_RUN_BACKUP_TESTS") != "1":
        raise ArchiveError("Set COINPUP_RUN_BACKUP_TESTS=1 only for disposable CI databases.")
    source = read_target("COINPUP_BACKUP_TEST_SOURCE_URL")
    target = read_target("COINPUP_BACKUP_TEST_TARGET_URL")
    if (
        target.database != "coinpup_restore_test"
        or source.database == target.database
        or (source.host, source.port, source.user) != (target.host, target.port, target.user)
    ):
        raise ArchiveError(
            "CI target must be coinpup_restore_test on the same test server and user."
        )
    # Refuse existing target and existing identity: never overwrite or reset either.
    with source.connect(autocommit=True) as connection:
        if connection.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = %s)", (target.database,)
        ).fetchone()[0]:
            raise ArchiveError(
                "CI restore database already exists; use a fresh PostgreSQL service."
            )
        if connection.execute("SELECT EXISTS (SELECT 1 FROM administrators)").fetchone()[0]:
            raise ArchiveError(
                "CI source already has an administrator; use a fresh migrated source."
            )
        connection.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(target.database))
        )

    from coinpup_api.admin import create_admin
    from coinpup_api.auth import AuthService
    from coinpup_api.config import Settings
    from sqlalchemy import create_engine

    source_url = os.environ["COINPUP_BACKUP_TEST_SOURCE_URL"]
    target_url = os.environ["COINPUP_BACKUP_TEST_TARGET_URL"]
    # Accept plain PostgreSQL URLs in CLI configuration, consistently use psycopg in SQLAlchemy.
    source_url = source_url.replace("postgresql://", "postgresql+psycopg://", 1)
    target_url = target_url.replace("postgresql://", "postgresql+psycopg://", 1)
    settings = Settings(environment="test", database_url=source_url, _env_file=None)
    source_engine = create_engine(source_url, hide_parameters=True)
    target_engine = create_engine(target_url, hide_parameters=True)
    try:
        password = secrets.token_urlsafe(32)
        administrator_id = create_admin(source_engine, "backup-ci-fixture", password)
        identity, token = AuthService(settings, source_engine).login("backup-ci-fixture", password)
        if identity.id != administrator_id:
            raise ArchiveError("CI fixture login did not match its administrator.")
        card_number = fictional_pan()
        marker = "fictional-" + secrets.token_hex(16)
        structure = create_structure_fixture(source_engine, administrator_id, card_number)
        platform = create_platform_fixture(source_engine, administrator_id, structure, marker)
        financial = create_financial_fixture(source_engine, administrator_id, structure)
        website = create_website_fixture(source_engine, administrator_id, structure, marker)
        expected_structure = structure_state(source_engine, administrator_id)
        expected_changes = change_state(source_engine, administrator_id)
        expected_sequence = change_sequence_state(source)
        source_engine.dispose()
        before = snapshot(source)
        required_tables = {
            "assets",
            "entities",
            "ledgers",
            "accounts",
            "account_assets",
            "categories",
            "financial_operations",
            "journals",
            "journal_lines",
            "opening_positions",
            "command_receipts",
            "platform_transfers",
            "websites",
            "website_accounts",
            "website_bindings",
            "change_log",
        }
        if any(not before.get(table) for table in required_tables):
            raise ArchiveError(
                "CI business structure tables must contain fixture rows before backup."
            )
        with tempfile.TemporaryDirectory(prefix="coinpup-backup-check-") as temporary:
            archive = Path(temporary) / "backup"
            backup_database(source, archive)
            verify_archive_privacy(archive, source, (card_number, marker, platform["address"]))
            restore_database(target, archive, target.database)
            try:
                restore_database(target, archive, target.database)
            except ArchiveError as error:
                if "not empty" not in str(error):
                    raise
            else:
                raise ArchiveError("Second restore should have refused the nonempty target.")
        if before != snapshot(source) or before != snapshot(target):
            raise ArchiveError("Source/restore application rows or migration revision differ.")
        from coinpup_api.ledger.service import LedgerService
        from coinpup_api.websites.service import WebsiteService

        card_account = structure["card_account"]
        for engine in (source_engine, target_engine):
            if WebsiteService(engine).accounts(administrator_id, website.ledger_id) != [website]:
                raise ArchiveError(
                    "The private website profile or payment binding failed recovery."
                )
            if AuthService(settings, engine).get_session(token).id != administrator_id:
                raise ArchiveError("Restored or original session is not usable.")
            stored_card = LedgerService(engine).read_card_number(
                administrator_id, card_account.ledger_id, card_account.id
            )
            if stored_card.card_number != card_number:
                raise ArchiveError("The private card fixture did not survive database restoration.")
            if structure_state(engine, administrator_id) != expected_structure:
                raise ArchiveError(
                    "Restored or original business structure differs from its fixture."
                )
            if financial_state(engine, administrator_id, structure) != financial["balances"]:
                raise ArchiveError("Restored or original exact account balances differ.")
            if company_classification(engine, structure["company"].ledger.id) != {
                "income": "0.00",
                "expense": "100.00",
            }:
                raise ArchiveError(
                    "Restored or original company expense includes transfer principal."
                )
        from coinpup_api.ledger.posting import PostingService

        replayed = PostingService(target_engine).post_expense(
            administrator_id,
            financial["ledger_id"],
            financial["request"],
            financial["key"],
        )
        if replayed != financial["receipt"]:
            raise ArchiveError("Restored idempotency replay did not return its original receipt.")
        verify_sealed_journal(target_engine, financial["receipt"].journal_id)
        transfer = financial["transfer"]
        service = PostingService(target_engine)
        transfer_replay = service.post_transfer(
            administrator_id, transfer["ledger_id"], transfer["request"], transfer["key"]
        )
        if (
            transfer_replay != transfer["receipt"]
            or service.get_operation(
                administrator_id, transfer["ledger_id"], transfer["receipt"].id
            ).latest_posting
            != transfer["receipt"]
        ):
            raise ArchiveError(
                "Restored transfer replay/read changed its original two-account receipt."
            )
        verify_sealed_journal(target_engine, transfer["receipt"].journal_id)
        for fixture in financial["fees"]:
            fee_replay = getattr(service, fixture["method"])(
                administrator_id, fixture["ledger_id"], fixture["request"], fixture["key"]
            )
            if (
                fee_replay != fixture["receipt"]
                or service.get_operation(
                    administrator_id, fixture["ledger_id"], fixture["receipt"].id
                ).latest_posting
                != fixture["receipt"]
            ):
                raise ArchiveError("Restored principal/fee read or replay changed its receipt.")
            listed = {
                operation.id: operation.latest_posting
                for operation in service.list_operations(administrator_id, fixture["ledger_id"])
            }
            if listed.get(fixture["receipt"].id) != fixture["receipt"]:
                raise ArchiveError("Restored operation list omitted or changed a fee receipt.")
            verify_sealed_journal(target_engine, fixture["receipt"].journal_id, component_no=1)
        verify_restored_revisions(target_engine, administrator_id, financial["revisions"])
        verify_restored_platform(target_engine, administrator_id, platform)
        if before != snapshot(target) or before != snapshot(source):
            raise ArchiveError("Replay or rejected journal append changed restored/source data.")
        if change_sequence_state(target) != expected_sequence:
            raise ArchiveError("Database restore changed the exact identity sequence state.")
        verify_change_continuation(
            target_engine,
            target,
            administrator_id,
            structure["personal"].ledger.id,
            expected_changes,
        )
        if snapshot(source) != before:
            raise ArchiveError("Restored cursor continuation changed the source database.")
        print("Backup/restore verified: all application tables and migration rows match exactly.")
        print("Sessions, owned ledgers, multi-asset accounts, categories and archives resolve.")
        print(
            "Exact balances, original idempotency receipt and sealed journal protection verified."
        )
        print("Bank/cash transfer and card repayment preserve balances without duplicate expense.")
        print("FX and BTC principal/fees remain exact; fee-component journals remain sealed.")
        print("Platform transfers retain bilateral detail and both original command receipts.")
        print("Platform profiles and per-asset address details survive restoration unchanged.")
        print(
            "Corrections/cancellations preserve exact reversals, version history and old receipts."
        )
        print("Test databases retained; no DROP ran.")
        print(
            "Change pages and identity restored; saved cursors continue after a real target write."
        )
    finally:
        source_engine.dispose()
        target_engine.dispose()


def main():
    try:
        check_backup_restore()
    except ArchiveError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (psycopg.Error, OSError):
        print(
            "Backup/restore CI database or filesystem check failed; details suppressed.",
            file=sys.stderr,
        )
        return 1
    except Exception:
        print(
            "Backup/restore CI authentication or comparison failed; details suppressed.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
