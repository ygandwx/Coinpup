import { cloneElement, useEffect, useId, useRef, useState } from "react";
import type { ReactElement } from "react";
import { ApiError, readJson } from "./api";
import type { Session } from "./api";
import type { Account, Asset, Category, Entity } from "./ledger-api";
import { listAccounts } from "./ledger-api";
import type { Locale } from "./i18n";
import type { components } from "./generated/openapi";
import { AccountPicker } from "./AccountPicker";
import type { PendingWebsiteRecord } from "./pending-website-record";
import type { PendingWebsiteExpense } from "./pending-website-expense";

export type Schema = components["schemas"];
export type Site = Schema["WebsiteView"];
export type Login = Schema["WebsiteAccountView"];
export function availableLogin(login: Login, sites: Site[]) {
    return login.status === "active" && sites.some((s) => s.id === login.website_id && !s.archived);
}
export type Binding = Schema["WebsiteBindingView"];
export type Impact = Schema["PaymentToolImpact"];
export type Tab = "directory" | "subscriptions" | "spend" | "cards";
export type Context = {
    session: Session;
    entity: Entity;
    entities: Entity[];
    accounts: Account[];
    assets: Asset[];
    categories: Category[];
    locale: Locale;
    onUnauthorized: () => void;
    controller: PendingWebsiteExpense;
    records: PendingWebsiteRecord;
    editTool: (account: Account) => void;
};
export const translator = (locale: Locale) => (zh: string, en: string) =>
    locale === "zh" ? zh : en;
export const endpoint = (ledger: string, path: string) =>
    `/api/v1/ledgers/${encodeURIComponent(ledger)}/${path}`;
export async function pages<T>(read: (offset: number) => Promise<T[]>) {
    const all: T[] = [];
    for (let offset = 0; offset <= 100000; offset += 100) {
        const page = await read(offset);
        all.push(...page);
        if (page.length < 100) return all;
    }
    throw new ApiError("server");
}
export function rows<T>(ledger: string, path: string, signal: AbortSignal) {
    return pages<T>((offset) =>
        readJson<T[]>(
            endpoint(ledger, path) +
                (path.includes("?") ? "&" : "?") +
                `limit=100&offset=${offset}`,
            signal,
        ),
    );
}
export function useRead<T>(
    scope: string,
    load: (signal: AbortSignal) => Promise<T>,
    unauthorized: () => void,
) {
    const [data, setData] = useState<{ scope: string; value: T } | null>(null);
    const [error, setError] = useState<{ scope: string; value: unknown } | null>(null);
    const ref = useRef({ load, unauthorized });
    ref.current = { load, unauthorized };
    useEffect(() => {
        const abort = new AbortController();
        setError(null);
        setData(null);
        void ref.current.load(abort.signal).then(
            (value) => {
                if (!abort.signal.aborted) setData({ scope, value });
            },
            (value) => {
                if (abort.signal.aborted) return;
                if (value instanceof ApiError && value.kind === "unauthorized")
                    ref.current.unauthorized();
                else setError({ scope, value });
            },
        );
        return () => abort.abort();
    }, [scope]);
    return {
        data: data?.scope === scope ? data.value : null,
        error: error?.scope === scope ? error.value : null,
    };
}
export function useTools(ctx: Context, ledger: string, retainedDraftTool?: string | null) {
    return useRead(
        ledger + ":" + (retainedDraftTool ?? ""),
        async (signal) => {
            const [accounts, summaries] = await Promise.all([
                ledger === ctx.entity.ledger.id
                    ? Promise.resolve(ctx.accounts)
                    : pages((offset) =>
                          listAccounts(
                              ledger,
                              { include_archived: true, limit: 100, offset },
                              signal,
                          ),
                      ),
                rows<Schema["PaymentToolSummary"]>(ledger, "payment-tools", signal),
            ]);
            const usable = new Set(
                summaries
                    .filter((s) => s.status === "active" || s.payment_tool_id === retainedDraftTool)
                    .map((s) => s.payment_tool_id),
            );
            return accounts.filter((a) => !a.archived && usable.has(a.id));
        },
        ctx.onUnauthorized,
    );
}
export function Field({
    label,
    children,
}: {
    label: string;
    children: ReactElement<{ id?: string }>;
}) {
    const id = useId();
    return (
        <div className="field">
            <label htmlFor={id}>{label}</label>
            {cloneElement(children, { id })}
        </div>
    );
}
export function ToolPicker({
    ctx,
    tools,
    value,
    change,
    label,
    required = true,
}: {
    required?: boolean;
    ctx: Context;
    tools: Account[];
    value: string;
    change: (id: string) => void;
    label: string;
}) {
    const id = useId();
    const t = translator(ctx.locale);
    return (
        <div className="field">
            <label htmlFor={id}>{label}</label>
            <AccountPicker
                id={id}
                locale={ctx.locale}
                accounts={tools}
                required={required}
                retainedLabel={t("此工具暂不可选", "Tool currently unavailable")}
                value={value}
                onChange={change}
                placeholder={t("选择支付工具", "Select payment tool")}
            />
        </div>
    );
}
export function LedgerSelect({
    ctx,
    value,
    change,
    label,
}: {
    ctx: Context;
    value: string;
    change: (id: string) => void;
    label: string;
}) {
    return (
        <Field label={label}>
            <select value={value} required onChange={(e) => change(e.target.value)}>
                {ctx.entities
                    .filter((x) => !x.archived || x.ledger.id === value)
                    .map((e) => (
                        <option key={e.id} value={e.ledger.id}>
                            {e.name}
                        </option>
                    ))}
            </select>
        </Field>
    );
}
export const stateLabel = (t: ReturnType<typeof translator>, status: string) =>
    (
        ({
            active: t("正常", "Active"),
            suspended: t("暂停", "Suspended"),
            archived: t("已归档", "Archived"),
            frozen: t("冻结", "Frozen"),
            lost: t("挂失", "Lost"),
            disabled: t("停用", "Disabled"),
            closed: t("注销", "Closed"),
            expired: t("过期", "Expired"),
            paused: t("暂停", "Paused"),
            cancelled: t("已取消", "Cancelled"),
            deferred: t("延期", "Deferred"),
            finished: t("已完成", "Finished"),
            posted: t("已入账", "Posted"),
            pending: t("待确认", "Pending"),
            confirmed: t("已入账", "Posted"),
            not_charged: t("未扣款", "Not charged"),
        }) as Record<string, string>
    )[status] ?? status;
export function timestamp(value: string, locale: Locale) {
    return new Intl.DateTimeFormat(locale === "zh" ? "zh-CN" : "en", {
        dateStyle: "medium",
        timeStyle: "short",
    }).format(new Date(value));
}
