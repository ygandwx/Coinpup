import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { test, protectFixtureValues } from "./private-account-test";
import { api, expectNoOverflow, fictionalName, login, selectLedger } from "./helpers";
import type { Account, Category, Entity } from "../src/ledger-api";
import type { Login, Site } from "../src/website-ui";
import type { ChargeReceipt } from "../src/pending-website-expense";
import type { Draft } from "../src/WebsiteSpending";
import type { Plan } from "../src/SubscriptionPlans";

async function createSiteLogin(
    page: Page,
    ledger: string,
    name: string,
    identifier: string,
    card: Account,
) {
    const area = page.getByRole("region", { name: "Manage websites and subscriptions" });
    await area.getByRole("button", { name: "New website", exact: true }).click();
    const form = area.getByRole("form", { name: "New website", exact: true });
    await form.getByLabel("Website name").fill(name);
    await form.getByLabel("Website URL").fill("https://example.invalid");
    await form.getByRole("button", { name: "Save", exact: true }).click();
    await expect(area.getByRole("heading", { name, exact: true })).toBeVisible();
    const site = (await api<Site[]>(page, "GET", ledger + "/websites")).find(
        (s) => s.name === name,
    )!;
    await area.getByRole("button", { name: "New website account", exact: true }).click();
    const account = area.getByRole("form", { name: "New website account", exact: true });
    await account.getByLabel("Website", { exact: true }).selectOption(site.id);
    await account.getByLabel("Login email, username or ID").fill(identifier);
    await account.getByRole("button", { name: "Save", exact: true }).click();
    const row = area
        .locator("article")
        .filter({ has: page.getByRole("heading", { name, exact: true }) });
    await row.getByRole("button", { name: "Payment bindings", exact: true }).click();
    await row.getByRole("button", { name: "Manage binding", exact: true }).click();
    const binding = row.getByRole("form", { name: "Set payment tool" });
    await binding.getByLabel("Payment tool", { exact: true }).selectOption(card.id);
    await binding.getByRole("button", { name: "Confirm binding" }).click();
    await expect
        .poll(
            async () =>
                (await api<Login[]>(page, "GET", ledger + "/website-accounts")).find(
                    (l) => l.website_id === site.id,
                )?.current_binding?.payment_tool_id,
        )
        .toBe(card.id);
    return (await api<Login[]>(page, "GET", ledger + "/website-accounts")).find(
        (l) => l.website_id === site.id,
    )!;
}

test("site logins, charge review and bulk card replacement preserve original charges", async ({
    page,
}) => {
    test.setTimeout(120000);
    await page.addInitScript(() => localStorage.setItem("coinpup.locale", "en"));
    await login(page);
    const entity = await api<Entity>(page, "POST", "/api/v1/entities", {
        kind: "personal",
        name: fictionalName("website ledger"),
        base_asset_id: "USD",
        template_key: "personal_default",
        locale: "en",
    });
    const ledger = "/api/v1/ledgers/" + entity.ledger.id;
    const cards: Account[] = [];
    for (const title of ["first card", "new card"])
        cards.push(
            await api<Account>(page, "POST", ledger + "/accounts", {
                name: fictionalName(title),
                kind: "credit_card",
                asset_ids: ["USD"],
            }),
        );
    const category = (await api<Category[]>(page, "GET", ledger + "/categories")).find(
        (c) => c.kind === "expense",
    )!;
    await page.reload();
    await selectLedger(page, entity.name);
    await page.getByRole("button", { name: "Websites & subscriptions", exact: true }).click();
    const area = page.getByRole("region", { name: "Manage websites and subscriptions" });
    const users = [randomUUID() + "@example.invalid", randomUUID() + "@example.invalid"];
    protectFixtureValues(...users);
    const first = await createSiteLogin(page, ledger, fictionalName("Hosting"), users[0], cards[0]);
    const secondName = fictionalName("Domain");
    const second = await createSiteLogin(page, ledger, secondName, users[1], cards[0]);
    await area.getByRole("button", { name: "Expenses and history", exact: true }).click();
    await area.getByRole("button", { name: "New website expense" }).click();
    const spend = area.getByRole("form", { name: "Website expense", exact: true });
    await spend.getByLabel("Website account", { exact: true }).selectOption(first.id);
    await expect(spend.getByLabel("Payment tool", { exact: true })).toHaveValue(cards[0].id);
    await spend.getByLabel("Expense category").selectOption(category.id);
    await spend.getByLabel("Original currency").selectOption("EUR");
    await spend.getByLabel("Original amount").fill("10.00");
    await spend.getByLabel("Actual charge before fees").fill("11.29");
    await spend.getByLabel("Fee in charged currency").fill("0.23");
    await spend.getByRole("button", { name: "Review expense", exact: true }).click();
    await spend.getByRole("button", { name: "Confirm posting", exact: true }).click();
    await expect(area.getByText("Expense posted.", { exact: true })).toBeVisible();
    const previous = await api<ChargeReceipt[]>(page, "GET", ledger + "/website-expenses");
    expect(previous).toHaveLength(1);
    await area.getByRole("button", { name: "Scheduled items", exact: true }).click();
    await area.getByRole("button", { name: "New scheduled item", exact: true }).click();
    const plan = area.getByRole("form", { name: "New scheduled item", exact: true });
    const title = fictionalName("Service renewal");
    await plan.getByLabel("Item title").fill(title);
    const firstDue = new Date();
    firstDue.setUTCDate(1);
    firstDue.setUTCMonth(firstDue.getUTCMonth() - 1);
    await plan.getByLabel("First planned date").fill(firstDue.toISOString().slice(0, 10));
    await plan.getByLabel("Website account").selectOption(first.id);
    await plan.getByLabel("Expense category").selectOption(category.id);
    await plan.getByLabel("Estimated amount").fill("15.00");
    await plan.getByLabel("Create a pending charge on each due date").check();
    await plan.getByRole("button", { name: "Save item", exact: true }).click();
    await expect(area.getByRole("heading", { name: new RegExp(title) })).toBeVisible();
    await area.getByRole("button", { name: "Retire or replace a tool", exact: true }).click();
    await area.getByLabel("Inspect payment tool").selectOption(cards[0].id);
    await area.getByLabel("Replacement tool (optional)").selectOption(cards[1].id);
    await area.getByLabel("Reason for change").fill("Fictional renewal");
    await area.getByRole("button", { name: "Review change" }).click();
    await expect(area.getByText(title, { exact: false }).first()).toBeVisible();
    await area.getByRole("button", { name: "Confirm change", exact: true }).click();
    await expect(area.getByText("Changes saved.", { exact: true })).toBeVisible();
    const accounts = await api<Login[]>(page, "GET", ledger + "/website-accounts"),
        drafts = await api<Draft[]>(page, "GET", ledger + "/expense-drafts");
    expect(accounts.every((a) => a.current_binding?.payment_tool_id === cards[1].id)).toBe(true);
    expect((await api<Plan[]>(page, "GET", ledger + "/expense-plans"))[0].payment_tool_id).toBe(
        cards[1].id,
    );
    expect(drafts).toHaveLength(2);
    expect(drafts[0].payment_tool_id).toBe(cards[0].id);
    await area.getByRole("button", { name: "Expenses and history", exact: true }).click();
    await area.getByLabel("Filter by payment tool").selectOption(cards[0].id);
    await expect(area.getByText(previous[0].operation_id, { exact: false })).toBeVisible();
    expect(
        await api<ChargeReceipt[]>(
            page,
            "GET",
            ledger + "/website-expenses?website_account_id=" + first.id,
        ),
    ).toEqual(previous);
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await expect(
        page
            .getByRole("region", { name: "Charges and upcoming due dates" })
            .getByText(title, { exact: false })
            .first(),
    ).toBeVisible();
    await page.getByRole("button", { name: "View all scheduled items" }).click();
    await area.getByRole("button", { name: "Not charged", exact: true }).first().click();
    await area.getByRole("button", { name: "Confirm not charged", exact: true }).click();
    await expect(area.getByRole("button", { name: "Review charge", exact: true })).toHaveCount(1);
    expect(await api<ChargeReceipt[]>(page, "GET", ledger + "/website-expenses")).toEqual(previous);
    await area.getByRole("button", { name: "Review charge", exact: true }).click();
    const confirm = area.getByRole("form", { name: "Confirm pending charge" });
    await expect(confirm.getByLabel("Payment tool", { exact: true })).toHaveValue(cards[0].id);
    await confirm.getByLabel("Payment tool", { exact: true }).selectOption(cards[1].id);
    await confirm.getByLabel("Original currency").selectOption("EUR");
    await confirm.getByLabel("Original amount").fill("18.00");
    await confirm.getByLabel("Actual charge before fees").fill("20.21");
    await confirm.getByLabel("Fee in charged currency").fill("0.36");
    await confirm.getByRole("button", { name: "Review expense", exact: true }).click();
    await confirm.getByRole("button", { name: "Confirm posting", exact: true }).click();
    await expect(area.getByText("Expense posted.", { exact: true })).toBeVisible();
    const final = await api<ChargeReceipt[]>(page, "GET", ledger + "/website-expenses");
    expect(final).toHaveLength(2);
    expect(final.find((r) => r.id === previous[0].id)).toEqual(previous[0]);
    expect(final.find((r) => r.draft_id)).toMatchObject({
        payment_tool_id: cards[1].id,
        booked_amount: "20.21",
        fee_amount: "0.36",
    });
    await area.getByRole("button", { name: "Website accounts", exact: true }).click();
    await area.getByLabel("Search websites or accounts").fill(secondName);
    const secondRow = area
        .locator("article")
        .filter({ has: page.getByRole("heading", { name: secondName, exact: true }) });
    await secondRow.getByRole("button", { name: "Payment bindings" }).click();
    await secondRow.getByRole("button", { name: "Manage binding" }).click();
    const binding = secondRow.getByRole("form", { name: "Set payment tool" });
    await binding.getByLabel("Payment tool", { exact: true }).selectOption("");
    await binding.getByRole("button", { name: "End binding" }).click();
    await expect
        .poll(
            async () =>
                (await api<Login[]>(page, "GET", ledger + "/website-accounts")).find(
                    (a) => a.id === second.id,
                )?.current_binding,
        )
        .toBeNull();
    await area.getByRole("button", { name: "Expenses and history", exact: true }).click();
    await page.getByRole("button", { name: "中文", exact: true }).click();
    await expect(page.getByRole("heading", { name: "已入账网站支出" })).toBeVisible();
    for (const width of [375, 320]) {
        await page.setViewportSize({ width, height: 800 });
        await expectNoOverflow(page);
    }
});

test("reminder-only items, card terms and freezing without a replacement", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("coinpup.locale", "en"));
    await login(page);
    const entity = await api<Entity>(page, "POST", "/api/v1/entities", {
        kind: "personal",
        name: fictionalName("card agenda ledger"),
        base_asset_id: "USD",
        template_key: "personal_default",
        locale: "en",
    });
    const ledger = "/api/v1/ledgers/" + entity.ledger.id;
    const card = await api<Account>(page, "POST", ledger + "/accounts", {
        kind: "credit_card",
        name: fictionalName("renewal card"),
        asset_ids: ["USD"],
    });
    await page.reload();
    await selectLedger(page, entity.name);
    await page.getByRole("button", { name: "Accounts", exact: true }).click();
    await page
        .getByTestId("account-" + card.id)
        .getByRole("button", { name: "Edit", exact: true })
        .click();
    const form = page.getByRole("dialog", { name: "Edit account", exact: true });
    const now = new Date(),
        day = String(now.getUTCDate()),
        expiry =
            String(now.getUTCMonth() + 1).padStart(2, "0") +
            "/" +
            String(now.getUTCFullYear()).slice(2);
    await form.getByLabel("Expiration date", { exact: true }).fill(expiry);
    await form.getByLabel("Statement day", { exact: true }).fill("1");
    await form.getByLabel("Payment due day", { exact: true }).fill(day);
    await form.getByLabel("Credit limit", { exact: true }).fill("1000.125");
    await form.getByLabel("Annual fee", { exact: true }).fill("24.45");
    await form.getByLabel("Annual fee currency", { exact: true }).selectOption("EUR");
    await form.getByLabel("Annual fee date", { exact: true }).fill(now.toISOString().slice(0, 10));
    await form.getByLabel("Card reminder language").selectOption("en");
    await form.getByRole("button", { name: "Save", exact: true }).click();
    await expect(form).toHaveCount(0);
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    const agenda = page.getByRole("region", { name: "Charges and upcoming due dates" });
    for (const label of ["Card expires", "Card annual fee", "Card repayment (transfer)"])
        await expect(agenda.getByText(label, { exact: false }).first()).toBeVisible();
    await agenda.getByRole("button", { name: "View all scheduled items" }).click();
    const area = page.getByRole("region", { name: "Manage websites and subscriptions" });
    await area.getByRole("button", { name: "New scheduled item", exact: true }).click();
    const plan = area.getByRole("form", { name: "New scheduled item" });
    const title = fictionalName("annual filing");
    await plan.getByLabel("Item title").fill(title);
    await plan.getByLabel("Item type").selectOption("annual_review");
    await plan.getByLabel("Frequency").selectOption("12");
    await plan.getByRole("button", { name: "Save item", exact: true }).click();
    await expect(area.getByRole("heading", { name: new RegExp(title) })).toBeVisible();
    expect((await api<Plan[]>(page, "GET", ledger + "/expense-plans"))[0]).toMatchObject({
        auto_generate: false,
        payment_tool_id: null,
    });
    await area.getByRole("button", { name: "Retire or replace a tool", exact: true }).click();
    await area.getByLabel("Inspect payment tool").selectOption(card.id);
    await area.getByLabel("New status").selectOption("frozen");
    await area.getByLabel("Reason for change").fill("Fictional temporary hold");
    await area.getByRole("button", { name: "Review change" }).click();
    await area.getByRole("button", { name: "Confirm change", exact: true }).click();
    await expect(area.getByText("Changes saved.", { exact: true })).toBeVisible();
    expect(await api(page, "GET", ledger + "/payment-tools/" + card.id + "/impact")).toMatchObject({
        status: "frozen",
    });
});
