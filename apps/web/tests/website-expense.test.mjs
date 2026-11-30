import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { randomUUID } from "node:crypto";
import { test } from "node:test";
registerHooks({
    resolve(specifier, context, next) {
        return next(
            specifier.startsWith(".") &&
                !/\.[a-z]+$/u.test(specifier) &&
                context.parentURL?.includes("/src/")
                ? specifier + ".ts"
                : specifier,
            context,
        );
    },
});
const { PendingWebsiteExpense } = await import("../src/pending-website-expense.ts");
const { ApiError } = await import("../src/api.ts");
const session = { user: { id: "fictional-owner" }, csrf_token: "fictional-first" };
const fixture = () => {
    const ledger = randomUUID(),
        draft = randomUUID(),
        body = {
            id: randomUUID(),
            website_account_id: randomUUID(),
            payer_ledger_id: randomUUID(),
            beneficiary_ledger_id: ledger,
            payment_tool_id: randomUUID(),
            category_id: randomUUID(),
            transaction_date: "2028-02-29",
            original_asset_id: "EUR",
            original_amount: "9007199254740993.11",
            booked_asset_id: "USD",
            booked_amount: "9007199254740993.12",
            fee_amount: "0.34",
            expected_version: 2,
        };
    return {
        ledger,
        draft,
        body,
        receipt: {
            ...body,
            ledger_id: ledger,
            draft_id: draft,
            website_id: randomUUID(),
            advance_id: randomUUID(),
            operation_id: randomUUID(),
            fee_operation_id: randomUUID(),
            fee_advance_id: randomUUID(),
        },
    };
};
test("website charge preserves the reviewed amounts, version and key through response loss and relogin", async () => {
    const f = fixture(),
        sent = [];
    const ctl = new PendingWebsiteExpense(async (s, p) => {
        sent.push([s.csrf_token, p]);
        if (sent.length === 1) throw new ApiError("network");
        if (sent.length === 2) throw new ApiError("unauthorized", 401);
        return f.receipt;
    });
    ctl.setOwner(session.user.id);
    await ctl.post(session, f.ledger, f.draft, f.body, 2, 2, f.receipt.website_id);
    assert.equal(ctl.getSnapshot().status, "unknown");
    f.body.booked_amount = "1.00";
    await ctl.retry(session);
    assert.equal(ctl.getSnapshot().status, "auth-required");
    assert.equal(ctl.getSnapshot().plan, null);
    const next = { ...session, csrf_token: "fictional-new" };
    ctl.setOwner(next.user.id);
    await ctl.retry(next);
    assert.equal(ctl.getSnapshot().status, "confirmed");
    assert.deepEqual(sent[0][1], sent[2][1]);
    assert.equal(JSON.parse(sent[2][1].bodyJson).booked_amount, "9007199254740993.12");
    assert.equal(sent[2][0], next.csrf_token);
});
test("a partial fee advance is not a confirmation, and another login cannot recover it", async () => {
    const f = fixture(),
        ctl = new PendingWebsiteExpense(async () => ({ ...f.receipt, fee_advance_id: null }));
    ctl.setOwner(session.user.id);
    await ctl.post(session, f.ledger, f.draft, f.body, 2, 2, f.receipt.website_id);
    assert.equal(ctl.getSnapshot().status, "unknown");
    ctl.setOwner("other-owner");
    assert.equal(ctl.getSnapshot().plan, null);
    await assert.rejects(() => ctl.retry(session));
});
test("invalid extra fractional digits are rejected before dispatch", async () => {
    const f = fixture(),
        ctl = new PendingWebsiteExpense(async () => assert.fail("invalid draft dispatched"));
    ctl.setOwner(session.user.id);
    await assert.rejects(
        () =>
            ctl.post(
                session,
                f.ledger,
                f.draft,
                { ...f.body, fee_amount: "0.005" },
                2,
                2,
                f.receipt.website_id,
            ),
        { code: "amount_precision" },
    );
    assert.equal(ctl.getSnapshot().status, "idle");
});
const { PendingWebsiteRecord } = await import("../src/pending-website-record.ts");

test("a lost pause or resume response cannot turn a later matching status into this edit's receipt", async (t) => {
    const ledger = randomUUID(),
        id = randomUUID(),
        ctl = new PendingWebsiteRecord();
    ctl.setOwner(session.user.id);
    for (const status of ["paused", "active"]) {
        const body = { expected_version: 3, status };
        const calls = [];
        const mock = t.mock.method(globalThis, "fetch", async (url, opts) => {
            calls.push([url, opts.body]);
            if (calls.length === 1) throw new Error("connection lost");
            if (calls.length === 2)
                return Response.json({ detail: { code: "version_conflict" } }, { status: 409 });
            return Response.json([
                { id, ledger_id: ledger, version: 5, status, defer_until: null },
            ]);
        });
        await ctl.save(session, ledger, `expense-plans/${id}/state`, body, "POST");
        assert.equal(ctl.getSnapshot().status, "unknown");
        body.expected_version = 5;
        await ctl.retry(session);
        assert.equal(ctl.getSnapshot().status, "conflict");
        assert.deepEqual(calls[0], calls[1]);
        assert.equal(ctl.getSnapshot().record.version, 5);
        mock.mock.restore();
        ctl.dismiss();
    }
});

test("a changed replacement or reason in a lifecycle receipt leaves the reviewed move unresolved", async (t) => {
    const ledger = randomUUID(),
        tool = randomUUID(),
        next = randomUUID(),
        ctl = new PendingWebsiteRecord();
    ctl.setOwner(session.user.id);
    const body = {
        status: "disabled",
        reason: "Fictional renewal",
        replacement_tool_id: next,
        preview_token: "a".repeat(64),
    };
    let tries = 0;
    t.mock.method(globalThis, "fetch", async () =>
        Response.json({
            ledger_id: ledger,
            payment_tool_id: tool,
            status: "disabled",
            preview_token: "b".repeat(64),
            history: [
                {
                    status: "disabled",
                    reason: body.reason,
                    replacement_tool_id: ++tries === 1 ? randomUUID() : next,
                },
            ],
        }),
    );
    await ctl.save(session, ledger, `payment-tools/${tool}/lifecycle`, body, "POST");
    assert.equal(ctl.getSnapshot().status, "unknown");
    await ctl.retry(session);
    assert.equal(ctl.getSnapshot().status, "confirmed");
});
test("partial card binding replies cannot confirm a version other than the reviewed increment", async (t) => {
    const ledger = randomUUID(),
        id = randomUUID(),
        tool = randomUUID(),
        ctl = new PendingWebsiteRecord();
    ctl.setOwner(session.user.id);
    t.mock.method(globalThis, "fetch", async () =>
        Response.json({
            ledger_id: ledger,
            id,
            version: 5,
            current_binding: { payer_ledger_id: ledger, payment_tool_id: tool },
        }),
    );
    await ctl.save(
        session,
        ledger,
        `website-accounts/${id}/bindings`,
        { expected_version: 3, payer_ledger_id: ledger, payment_tool_id: tool },
        "POST",
    );
    assert.equal(ctl.getSnapshot().status, "unknown");
});
