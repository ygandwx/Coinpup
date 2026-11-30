"""Synthetic end-to-end directory, cross-ledger binding and replacement scenarios."""

import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from coinpup_api import private_fields
from coinpup_api.ledger.schemas import EntityCreate
from coinpup_api.ledger.service import LedgerError, LedgerService
from coinpup_api.websites.models import PaymentToolChange
from coinpup_api.websites.service import require_charge_tool
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tests.fixtures.fictional_cards import fictional_pan

pytestmark = pytest.mark.integration


def create(client, path, value, **kwargs):
    result = client.post(path, json=value, **kwargs)
    assert result.status_code == 201, result.text
    return result.json()


def ledger(engine, owner, label):
    entity = LedgerService(engine).create_entity(
        owner,
        EntityCreate(
            kind="company",
            country_code="HK",
            company_type="private_limited",
            name="Fictional " + label,
            base_asset_id="USD",
            template_key="business_default",
        ),
    )
    return f"/api/v1/ledgers/{entity.ledger.id}", str(entity.ledger.id)


def tool(client, base, name, assets=("USD",), **params):
    return create(
        client,
        base + "/accounts",
        {
            "kind": "credit_card",
            "name": "Fictional " + name,
            "asset_ids": list(assets),
            **params,
        },
    )["id"]


def profile(client, base, name):
    site = create(
        client,
        base + "/websites",
        {
            "name": "Fictional " + name,
            "url": "https://fictional.example.invalid/site",
            "note": "Fictional confidential website note",
        },
    )
    record = create(
        client,
        base + "/website-accounts",
        {
            "website_id": site["id"],
            "identifier": name + "@fictional.example.invalid",
            "note": "Fictional private login metadata",
        },
    )
    return site, record


def test_profiles_require_ledger_and_restrict_deletion(authenticated_client):
    client, engine, owner = authenticated_client
    base, first = ledger(engine, owner, "website profiles")
    other, second = ledger(engine, owner, "paying entity")
    site, account = profile(client, base, "merchant")
    web, login = base + "/websites/" + site["id"], base + "/website-accounts/" + account["id"]
    payer = tool(client, other, "payer")
    secret = account["identifier"]
    # Credentials have no writable field or getter. HTTP errors do not echo submitted data.
    rejected = client.post(
        base + "/website-accounts",
        json={
            "identifier": secret,
            "website_id": site["id"],
            "password": "fictional forbidden secret",
        },
    )
    assert rejected.status_code == 422 and secret not in rejected.text
    assert "fictional forbidden secret" not in rejected.text
    assert (
        client.post(
            other + "/website-accounts", json={"website_id": site["id"], "identifier": "fictional"}
        ).status_code
        == 404
    )
    assert client.get(other + "/website-accounts/" + account["id"] + "/bindings").status_code == 404
    bind = {"expected_version": 1, "payer_ledger_id": second, "payment_tool_id": payer}
    assert client.post(login + "/bindings", json=bind).status_code == 409
    assert client.put("/api/v1/interledger/settings", json={"enabled": True}).status_code == 200
    assert (
        client.post(login + "/bindings", json=bind | {"payer_ledger_id": first}).status_code == 404
    )
    assert (
        client.post(
            login + "/bindings", json=bind, headers={"x-csrf-token": "fictional-bad"}
        ).status_code
        == 403
    )
    current = client.post(login + "/bindings", json=bind)
    assert current.status_code == 200 and current.json()["version"] == 2
    assert current.json()["current_binding"]["payer_ledger_id"] == second
    ended = client.post(login + "/bindings", json={"expected_version": 2})
    assert ended.json()["current_binding"] is None and ended.json()["version"] == 3
    history = client.get(login + "/bindings").json()
    assert len(history) == 1 and history[0]["ends_at"] >= history[0]["starts_at"]
    assert client.get(login + "/bindings?limit=1&offset=1").json() == []
    assert client.delete(login + "?expected_version=3").status_code == 409
    assert client.delete(web + "?expected_version=1").status_code == 409
    archived = client.put(
        login,
        json={
            "expected_version": 3,
            "website_id": site["id"],
            "identifier": secret,
            "status": "archived",
            "note": account["note"],
        },
    ).json()
    assert archived["status"] == "archived" and archived["version"] == 4
    assert client.post(login + "/bindings", json=bind | {"expected_version": 4}).status_code == 409
    assert client.get(base + "/website-accounts").json() == [archived]
    archived_site = client.put(
        web,
        json={
            "expected_version": 1,
            "name": site["name"],
            "archived": True,
            "url": site["url"],
            "note": site["note"],
        },
    )
    assert archived_site.status_code == 200 and archived_site.json()["version"] == 2
    assert client.get(base + "/websites").json() == [archived_site.json()]
    assert (
        client.post(
            base + "/website-accounts",
            json={"website_id": site["id"], "identifier": "fictional new"},
        ).status_code
        == 409
    )
    unused_site, unused = profile(client, base, "unused")
    assert (
        client.delete(
            base + "/website-accounts/" + unused["id"] + "?expected_version=1"
        ).status_code
        == 200
    )
    assert (
        client.delete(base + "/websites/" + unused_site["id"] + "?expected_version=1").status_code
        == 200
    )
    assert (
        client.post(
            base + "/websites", json={"id": unused_site["id"], "name": "Fictional re-use"}
        ).status_code
        == 409
    )
    # An exported SQL row contains authenticated envelopes, never decrypted fields.
    with engine.connect() as db:
        stored = json.dumps(
            [
                db.scalars(text(f"SELECT to_jsonb(t) FROM {table} t")).all()
                for table in ("website_accounts", "websites", "change_log")
            ]
        )
    for word in (secret, account["note"], site["url"], site["note"]):
        assert word not in stored
    assert "v1." in stored and secret not in client.get("/api/v1/changes").text
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(
            text("UPDATE website_bindings SET ends_at=NULL WHERE id=:id"), {"id": history[0]["id"]}
        )


def test_change_reviews_all_bindings_and_freezes_due_charges(authenticated_client, monkeypatch):
    client, engine, owner = authenticated_client
    base, book = ledger(engine, owner, "replacement")
    old = tool(client, base, "old", card_number=fictional_pan())
    new = tool(client, base, "new")
    wrong_currency = tool(client, base, "incompatible", ("EUR",))
    sites = [profile(client, base, name)[1] for name in ("hosting", "domain")]
    change = base + "/payment-tools/" + old

    def bind(account):
        result = client.post(
            base + "/website-accounts/" + account["id"] + "/bindings",
            json={"expected_version": 1, "payment_tool_id": old, "payer_ledger_id": book},
        )
        assert result.status_code == 200, result.text

    def replace(preview, target=None, status="disabled"):
        return client.post(
            change + "/lifecycle",
            json={
                "status": status,
                "reason": "Fictional replacement reason",
                "preview_token": preview["preview_token"],
                "replacement_tool_id": target,
            },
        )

    bind(sites[0])
    stale = client.get(change + "/impact").json()
    bind(sites[1])
    assert replace(stale, new).status_code == 409
    assert (
        client.patch(
            base + "/accounts/" + old, json={"expected_version": 1, "archived": True}
        ).status_code
        == 409
    )
    assert (
        client.patch(
            base + "/accounts/" + old, json={"expected_version": 1, "card_number": fictional_pan()}
        ).status_code
        == 409
    )
    # Pin civil dates; a missed charge is captured on the original card, not moved with the rule.
    from coinpup_api.subscriptions import service as schedules
    from coinpup_api.websites import lifecycle

    monkeypatch.setattr(schedules, "utc_today", lambda: date(2028, 2, 29))
    monkeypatch.setattr(lifecycle, "utc_today", lambda: date(2028, 2, 29))
    ids = {}
    for status in ("active", "paused", "deferred", "cancelled"):
        past = status == "active"
        plan = create(
            client,
            base + "/expense-plans",
            {
                "id": str(uuid4()),
                "title": "Fictional " + status,
                "item_type": "domain",
                "interval_months": 1,
                "anchor_date": "2028-01-31" if past else "2028-03-31",
                "auto_generate": True,
                "reminder_days": [0],
                "website_account_id": sites[0]["id"],
                "original_asset_id": "USD",
                "booked_asset_id": "USD",
                "estimated_amount": "5.00",
            },
        )
        ids[status] = plan["id"]
        if not past:
            payload = {"status": status, "expected_version": plan["version"]}
            if status == "deferred":
                payload["defer_until"] = "2028-06-30"
            response = client.post(base + "/expense-plans/" + plan["id"] + "/state", json=payload)
            assert response.status_code == 200, response.text
    reviewed = client.get(change + "/impact").json()
    assert len(reviewed["bindings"]) == 2
    assert reviewed["active_subscriptions"][0]["overdue_drafts"] == 2
    assert {row["status"] for row in reviewed["preserved_subscriptions"]} == {
        "paused",
        "deferred",
        "cancelled",
    }
    assert replace(reviewed).status_code == 409
    assert replace(reviewed, wrong_currency).status_code == 409
    assert client.get(change + "/impact").json() == reviewed
    assert client.get(base + "/expense-drafts").json() == []
    changed = replace(reviewed, new)
    assert changed.status_code == 200, changed.text
    changed = changed.json()
    assert changed["status"] == "disabled" and changed["bindings"] == []
    assert (
        len(changed["pending_drafts"]) == 2 and changed["history"][0]["replacement_tool_id"] == new
    )
    for site in sites:
        history = client.get(base + "/website-accounts/" + site["id"] + "/bindings").json()
        assert [record["payment_tool_id"] for record in history] == [new, old]
        assert history[0]["starts_at"] == history[1]["ends_at"] and history[0]["ends_at"] is None
    plans = {
        row["id"]: row["payment_tool_id"] for row in client.get(base + "/expense-plans").json()
    }
    assert plans == {value: new if key == "active" else old for key, value in ids.items()}
    drafts = client.get(base + "/expense-drafts").json()
    assert {row["due_date"] for row in drafts} == {"2028-01-31", "2028-02-29"}
    assert {(row["payment_tool_id"], row["status"]) for row in drafts} == {(old, "pending")}
    assert client.get(base + "/operations").json() == []
    with engine.connect() as db:
        raw = db.scalar(text("SELECT to_jsonb(t) FROM payment_tool_changes t"))
        assert raw["reason_ciphertext"].startswith(
            "v1."
        ) and "Fictional replacement reason" not in str(raw)
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(
            text("DELETE FROM payment_tool_changes WHERE payment_tool_id=:tool"), {"tool": old}
        )


def test_inactive_card_blocks_new_charges_but_preserves_replay_and_repayments(authenticated_client):
    client, engine, owner = authenticated_client
    base, _ = ledger(engine, owner, "old card repayment")
    card = tool(client, base, "recorded charge")
    bank = create(
        client, base + "/accounts", {"name": "Fictional bank", "kind": "bank", "asset_ids": ["USD"]}
    )["id"]
    category = next(
        row for row in client.get(base + "/categories").json() if row["kind"] == "expense"
    )["id"]
    charge = {
        "account_id": card,
        "asset_id": "USD",
        "amount": "15.50",
        "transaction_date": "2027-01-06",
        "recognition_date": "2027-01-06",
        "splits": [{"category_id": category, "amount": "15.50"}],
    }

    def post(path, body, key):
        return client.post(base + path, json=body, headers={"Idempotency-Key": key})

    assert (
        post(
            "/opening-balances",
            {
                "account_id": bank,
                "asset_id": "USD",
                "amount": "99.00",
                "transaction_date": "2027-01-01",
            },
            "opening",
        ).status_code
        == 201
    )
    original = post("/expenses", charge, "original-expense")
    assert original.status_code == 201, original.text
    changes = base + "/payment-tools/" + card
    for state in ("frozen", "lost", "active", "expired", "disabled", "closed"):
        preview = client.get(changes + "/impact").json()
        changed = client.post(
            changes + "/lifecycle",
            json={
                "status": state,
                "reason": "Fictional state event",
                "preview_token": preview["preview_token"],
            },
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["status"] == state
    assert len(changed.json()["history"]) == 6
    blocked = post("/expenses", charge, "new-expense")
    assert (
        blocked.status_code == 409 and blocked.json()["detail"]["code"] == "payment_tool_inactive"
    )
    assert post("/expenses", charge, "original-expense").json() == original.json()
    pay = post(
        "/transfers",
        {
            "source_account_id": bank,
            "destination_account_id": card,
            "asset_id": "USD",
            "amount": "15.50",
            "transaction_date": "2027-01-20",
        },
        "repay-once",
    )
    assert pay.status_code == 201 and pay.json()["kind"] == "transfer"
    assert (
        client.get(base + "/operations/" + original.json()["id"]).json()["latest_posting"]
        == original.json()
    )
    assert len(client.get(base + "/operations").json()) == 3
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM financial_operations WHERE kind='expense'")) == 1
        )


def test_closed_tool_blocks_new_interledger_advances_and_supplier_payouts(authenticated_client):
    client, engine, owner = authenticated_client
    payer, payer_id = ledger(engine, owner, "payer")
    beneficiary, beneficiary_id = ledger(engine, owner, "beneficiary")
    card = tool(client, payer, "cancelled")
    changes = payer + "/payment-tools/" + card
    version = client.get(changes + "/impact").json()["preview_token"]
    assert (
        client.post(
            changes + "/lifecycle",
            json={"status": "closed", "preview_token": version, "reason": "Fictional closure"},
        ).status_code
        == 200
    )
    supplier = create(
        client,
        payer + "/business-parties",
        {"id": str(uuid4()), "name": "Fictional supplier", "role": "supplier"},
    )
    blocked = client.post(
        payer + "/business-payments",
        headers={"Idempotency-Key": "fictional-payout"},
        json={
            "id": str(uuid4()),
            "direction": "payout",
            "party_id": supplier["id"],
            "account_id": card,
            "asset_id": "USD",
            "amount": "4.50",
            "transaction_date": "2027-01-06",
        },
    )
    assert (
        blocked.status_code == 409 and blocked.json()["detail"]["code"] == "payment_tool_inactive"
    ), blocked.text
    assert client.put("/api/v1/interledger/settings", json={"enabled": True}).status_code == 200
    category = next(
        row for row in client.get(beneficiary + "/categories").json() if row["kind"] == "expense"
    )["id"]
    rejected = client.post(
        "/api/v1/interledger/advances",
        headers={"Idempotency-Key": "fictional-advance"},
        json={
            "payer_ledger_id": payer_id,
            "beneficiary_ledger_id": beneficiary_id,
            "payer_account_id": card,
            "expense_category_id": category,
            "asset_id": "USD",
            "amount": "4.50",
            "transaction_date": "2027-01-06",
        },
    )
    assert (
        rejected.status_code == 409 and rejected.json()["detail"]["code"] == "payment_tool_inactive"
    ), rejected.text
    assert (
        client.get(payer + "/operations").json()
        == client.get(beneficiary + "/operations").json()
        == []
    )


def test_frozen_draft_can_confirm_charge_dates_with_recorded_active_time(authenticated_client):
    client, engine, owner = authenticated_client
    base, book = ledger(engine, owner, "statement check")
    card = tool(client, base, "statement card")
    with Session(engine) as session, session.begin():
        # Synthetic historical records simulate a tool frozen for two complete statement days.
        for index, (day, hour, state) in enumerate(
            [(8, 13, "frozen"), (11, 9, "active"), (12, 0, "closed")], 1
        ):
            change = PaymentToolChange(
                id=uuid4(),
                ledger_id=book,
                payment_tool_id=card,
                version=index,
                status=state,
                changed_at=datetime(2020, 1, day, hour, tzinfo=UTC),
            )
            change.reason_ciphertext = private_fields.encrypt(
                "Fictional historical event", change.__tablename__, "reason", book, change.id
            )
            session.add(change)
            session.flush()
        for day in (7, 8, 11):
            assert (
                str(
                    require_charge_tool(
                        session, owner, book, card, date(2020, 1, day), snapshot=True
                    ).id
                )
                == card
            )
        for day in (9, 10, 12, 13):
            with pytest.raises(LedgerError, match="inactive"):
                require_charge_tool(session, owner, book, card, date(2020, 1, day), snapshot=True)
        with pytest.raises(LedgerError):
            require_charge_tool(session, owner, book, card, date(2020, 1, 7))


def test_legacy_linked_card_upgrade_and_private_erasure_preserve_suffix(authenticated_client):
    client, engine, owner = authenticated_client
    base, book = ledger(engine, owner, "historical masked identity")
    pan = fictional_pan()
    old = tool(client, base, "legacy", details={"card_last_four": pan[-4:]})
    _, account = profile(client, base, "legacy")
    assert (
        client.post(
            base + "/website-accounts/" + account["id"] + "/bindings",
            json={"expected_version": 1, "payment_tool_id": old, "payer_ledger_id": book},
        ).status_code
        == 200
    )
    route = base + "/accounts/" + old
    other_suffix = "0000" if pan[-4:] != "0000" else "1111"
    assert (
        client.patch(
            route, json={"expected_version": 1, "details": {"card_last_four": other_suffix}}
        ).status_code
        == 409
    )
    upgraded = client.patch(route, json={"expected_version": 1, "card_number": pan})
    assert upgraded.status_code == 200 and upgraded.json()["has_card_number"]
    cleared = client.patch(route, json={"expected_version": 2, "card_number": None})
    assert cleared.status_code == 200 and not cleared.json()["has_card_number"]
    assert cleared.json()["details"]["card_last_four"] == pan[-4:]
    assert client.post(route + "/card-number").json()["card_number"] is None


def test_natural_expiry_preserves_leap_day_charges_and_allows_replacement(authenticated_client):
    client, engine, owner = authenticated_client
    base, book = ledger(engine, owner, "natural expiry")
    old = tool(client, base, "dated card", details={"expiry": "02/38"})
    new = tool(client, base, "replacement card", details={"expiry": "02/39"})
    legacy = tool(client, base, "legacy card without expiry")
    _, account = profile(client, base, "expiry")
    binding = base + "/website-accounts/" + account["id"] + "/bindings"
    result = client.post(
        binding, json={"payment_tool_id": old, "payer_ledger_id": book, "expected_version": 1}
    )
    assert result.status_code == 200
    route = base + "/payment-tools/" + old
    pre_expiry = client.get(route + "/impact").json()
    assert pre_expiry["status"] == "active" and not pre_expiry["naturally_expired"]
    # A migrated card profile can use the historical spelling of MM/YY.
    assert (
        client.patch(
            base + "/accounts/" + old,
            json={"expected_version": 1, "details": {"cardExpiry": "02/24"}},
        ).status_code
        == 200
    )
    expired = client.get(route + "/impact").json()
    assert (expired["status"], expired["expires_on"], expired["naturally_expired"]) == (
        "expired",
        "2024-02-29",
        True,
    )
    assert not expired["history"] and len(expired["bindings"]) == 1
    summary = client.get(base + "/payment-tools").json()
    assert {r["payment_tool_id"]: r["status"] for r in summary} == {
        old: "expired",
        new: "active",
        legacy: "active",
    }
    assert all(set(r) == {"payment_tool_id", "ledger_id", "status"} for r in summary)
    assert len(client.get(base + "/payment-tools?limit=1&offset=1").json()) == 1
    _, unused = profile(client, base, "new")
    rejected = client.post(
        base + "/website-accounts/" + unused["id"] + "/bindings",
        json={"expected_version": 1, "payer_ledger_id": book, "payment_tool_id": old},
    )
    assert (
        rejected.status_code == 409 and rejected.json()["detail"]["code"] == "payment_tool_inactive"
    )
    with Session(engine) as session:
        assert (
            str(require_charge_tool(session, owner, book, old, date(2024, 2, 29), snapshot=True).id)
            == old
        )
        with pytest.raises(LedgerError):
            require_charge_tool(session, owner, book, old, date(2024, 3, 1), snapshot=True)
        with pytest.raises(LedgerError):
            require_charge_tool(session, owner, book, new, date(2040, 3, 1))
    replaced = client.post(
        route + "/lifecycle",
        json={
            "status": "expired",
            "replacement_tool_id": new,
            "reason": "Fictional expired card replacement",
            "preview_token": expired["preview_token"],
        },
    )
    assert replaced.status_code == 200 and not replaced.json()["naturally_expired"]
    assert replaced.json()["history"][0]["replacement_tool_id"] == new
    assert client.get(binding).json()[0]["payment_tool_id"] == new
