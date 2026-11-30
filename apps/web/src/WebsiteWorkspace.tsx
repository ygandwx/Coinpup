import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { readJson } from "./api";
import { businessError } from "./business-errors";
import type { Locale } from "./i18n";
import type { WriteMethod } from "./pending-website-record";
import { LoadingSkeleton } from "./LoadingSkeleton";
import { PaymentToolLifecycle } from "./PaymentToolLifecycle";
import { WebsiteDirectory } from "./WebsiteDirectory";
import { ExpenseEditor, ExpenseHistory } from "./WebsiteSpending";
import type { Draft } from "./WebsiteSpending";
import { SubscriptionPlans } from "./SubscriptionPlans";
import type { Plan } from "./SubscriptionPlans";
import { endpoint, rows, translator, useRead } from "./website-ui";
import type { Context, Login, Site, Schema, Tab } from "./website-ui";
import "./website-workspace.css";

export type WebsiteSave = (
    path: string,
    body: unknown,
    method: WriteMethod,
    done: () => void,
) => Promise<void>;
export function WebsiteAgenda({
    ledger,
    refresh,
    locale,
    onUnauthorized,
    onOpen,
}: {
    ledger: string;
    refresh: number;
    locale: Locale;
    onUnauthorized: () => void;
    onOpen: () => void;
}) {
    const t = translator(locale);
    const agenda = useRead(
        [ledger, refresh, locale].join(":"),
        (s) =>
            readJson<Schema["ExpenseAgenda"]>(
                endpoint(ledger, "expense-agenda?locale=" + locale),
                s,
            ),
        onUnauthorized,
    );
    const labels = {
        subscription: t("周期事项", "Scheduled item"),
        card_repayment: t("信用卡还款", "Card repayment"),
        card_fee: t("信用卡年费", "Annual fee"),
        card_expiry: t("卡片到期", "Card expiry"),
    };
    return (
        <section
            className="business-panel website-work"
            aria-label={t("扣款与近期到期", "Charges and upcoming due dates")}
        >
            <div className="section-heading">
                <h2>{t("扣款与近期到期", "Charges and upcoming due dates")}</h2>
                <button onClick={onOpen}>{t("查看全部事项", "View all scheduled items")}</button>
            </div>
            {agenda.error ? (
                <p role="alert">{businessError(agenda.error, locale)}</p>
            ) : !agenda.data ? (
                <LoadingSkeleton label={t("读取到期事项…", "Loading due items…")} />
            ) : (
                <>
                    <h3>
                        {t("待确认扣款", "Pending charges")} · {agenda.data.drafts.length}
                        {agenda.data.drafts.length === 100 ? "+" : ""}
                    </h3>
                    {agenda.data.drafts.slice(0, 5).map((d) => (
                        <div key={d.id}>
                            {d.title} · <time>{d.due_date}</time> · {d.estimated_amount ?? "—"}{" "}
                            {d.original_asset_id}
                        </div>
                    ))}
                    <h3>{t("未来 31 天", "Next 31 days")}</h3>
                    {agenda.data.upcoming.slice(0, 8).map((u) => (
                        <div key={[u.source_id, u.kind, u.due_date].join(":")}>
                            <time>{u.due_date}</time> · {labels[u.kind]} · {u.title}
                        </div>
                    ))}
                    {!agenda.data.upcoming.length && (
                        <p className="help-text">
                            {t("近期没有到期事项。", "Nothing due in the next 31 days.")}
                        </p>
                    )}
                    {agenda.data.upcoming.length > 8 && (
                        <details>
                            <summary>{t("其余到期事项", "More upcoming items")}</summary>
                            {agenda.data.upcoming.slice(8).map((u) => (
                                <p key={[u.source_id, u.kind, u.due_date].join(":")}>
                                    {u.due_date} · {labels[u.kind]} · {u.title}
                                </p>
                            ))}
                        </details>
                    )}
                </>
            )}
        </section>
    );
}
export function WebsiteWorkspace({
    ctx,
    tab,
    onTab,
    onChanged,
}: {
    ctx: Context;
    tab: Tab;
    onTab: (v: Tab) => void;
    onChanged: () => void;
}) {
    const ledger = ctx.entity.ledger.id,
        t = translator(ctx.locale),
        [revision, setRevision] = useState(0),
        [draft, setDraft] = useState<Draft | null>(null),
        [editor, setEditor] = useState(false);
    const [error, setError] = useState<unknown>(null);
    const master = useSyncExternalStore(ctx.records.subscribe, ctx.records.getSnapshot),
        charge = useSyncExternalStore(ctx.controller.subscribe, ctx.controller.getSnapshot);
    const [notice, setNotice] = useState<"saved" | "posted" | null>(null);
    const relatedMaster = master.plan?.ledgerId === ledger || master.status === "auth-required",
        relatedCharge = charge.plan?.ledgerId === ledger || charge.status === "auth-required";
    const loading =
        ["auth-required", "submitting", "unknown"].includes(master.status) ||
        ["auth-required", "submitting", "unknown"].includes(charge.status);
    const directory = useRead(
        ledger + ":" + revision,
        async (s) => {
            const [sites, logins] = await Promise.all([
                rows<Site>(ledger, "websites", s),
                rows<Login>(ledger, "website-accounts", s),
            ]);
            return { sites, logins };
        },
        ctx.onUnauthorized,
    );
    const schedules = useRead(
        [ledger, revision, tab === "subscriptions"].join(":"),
        async (s) => {
            if (tab !== "subscriptions") return { plans: [] as Plan[], drafts: [] as Draft[] };
            const [plans, drafts] = await Promise.all([
                rows<Plan>(ledger, "expense-plans", s),
                rows<Draft>(ledger, "expense-drafts", s),
            ]);
            return { plans, drafts };
        },
        ctx.onUnauthorized,
    );
    const latest = useRef(ctx);
    latest.current = ctx;
    useEffect(() => {
        if (master.status === "auth-required" || charge.status === "auth-required")
            latest.current.onUnauthorized();
    }, [master.status, charge.status]);
    const refresh = () => setRevision((v) => v + 1);
    const save: WebsiteSave = async (path, body, method, done) => {
        if (loading) return;
        setError(null);
        setNotice(null);
        try {
            await ctx.records.save(ctx.session, ledger, path, body, method);
            if (ctx.records.getSnapshot().status === "confirmed") {
                done();
                setNotice("saved");
                refresh();
            }
        } catch (e) {
            setError(e);
        }
    };
    const posted = () => {
        setEditor(false);
        setDraft(null);
        setNotice("posted");
        refresh();
        onChanged();
    };
    async function retry() {
        try {
            if (relatedCharge && charge.status === "unknown") {
                await ctx.controller.retry(ctx.session);
                if (ctx.controller.getSnapshot().status === "confirmed") posted();
            } else if (relatedMaster && master.status === "unknown") {
                await ctx.records.retry(ctx.session);
                if (ctx.records.getSnapshot().status === "confirmed") {
                    setNotice("saved");
                    refresh();
                }
            }
        } catch (e) {
            setError(e);
        }
    }
    const choices: Record<Tab, string> = {
        directory: t("网站账号", "Website accounts"),
        subscriptions: t("周期事项", "Scheduled items"),
        spend: t("支出与历史", "Expenses and history"),
        cards: t("停用与换卡", "Retire or replace a tool"),
    };
    const fail =
        error ||
        directory.error ||
        schedules.error ||
        (relatedMaster && master.error) ||
        (relatedCharge && charge.error);
    return (
        <section
            className="business-panel website-work"
            aria-label={t("网站与订阅管理", "Manage websites and subscriptions")}
        >
            <div className="website-tabs">
                {(Object.keys(choices) as Tab[]).map((k) => (
                    <button
                        key={k}
                        disabled={loading}
                        aria-pressed={k === tab}
                        onClick={() => {
                            onTab(k);
                            setNotice(null);
                            setError(null);
                            if (!loading) {
                                ctx.controller.dismiss();
                                ctx.records.dismiss();
                            }
                            setDraft(null);
                            setEditor(false);
                        }}
                    >
                        {choices[k]}
                    </button>
                ))}
                <button
                    disabled={loading}
                    onClick={() => {
                        ctx.records.dismiss();
                        ctx.controller.dismiss();
                        setNotice(null);
                        setError(null);
                        refresh();
                    }}
                >
                    {t("刷新记录", "Refresh records")}
                </button>
            </div>
            {notice && (
                <p role="status">
                    {notice === "posted"
                        ? t("支出已入账。", "Expense posted.")
                        : t("变更已保存。", "Changes saved.")}
                </p>
            )}
            {fail && (
                <p className="inline-error" role="alert">
                    {businessError(fail, ctx.locale)}
                </p>
            )}
            {(master.status === "conflict" || charge.status === "conflict") && (
                <p role="alert">
                    {t(
                        "记录已变化。刷新后复核版本，再提交新修改。",
                        "The record changed. Refresh and review its current version before making another change.",
                    )}
                </p>
            )}
            {(master.status === "unknown" || charge.status === "unknown") && (
                <div role="alert">
                    <p>
                        {t(
                            "提交结果待确认。使用原请求重试。",
                            "The result is unknown. Retry the original request.",
                        )}
                    </p>
                    <button onClick={() => void retry()}>
                        {t("重试原请求", "Retry original request")}
                    </button>
                </div>
            )}
            {master.status === "submitting" || charge.status === "submitting" ? (
                <p role="status">{t("正在提交…", "Submitting…")}</p>
            ) : null}
            {!directory.data ? (
                <LoadingSkeleton label={t("读取网站账号…", "Loading website accounts…")} />
            ) : (
                <>
                    {tab === "directory" && (
                        <WebsiteDirectory
                            ctx={ctx}
                            {...directory.data}
                            {...{ save, revision }}
                            busy={loading}
                        />
                    )}
                    {tab === "cards" && (
                        <PaymentToolLifecycle {...{ ctx, save, revision }} busy={loading} />
                    )}
                    {tab === "subscriptions" && schedules.data && (
                        <SubscriptionPlans
                            ctx={ctx}
                            {...directory.data}
                            {...schedules.data}
                            save={save}
                            busy={loading}
                            onConfirm={(d) => {
                                ctx.controller.dismiss();
                                setDraft(d);
                                setEditor(true);
                                onTab("spend");
                                setNotice(null);
                            }}
                        />
                    )}
                    {tab === "spend" && (
                        <>
                            <div className="section-heading">
                                <h2>{t("网站与订阅支出", "Website and subscription expenses")}</h2>
                                {!editor && (
                                    <button
                                        disabled={loading || ctx.entity.archived}
                                        onClick={() => {
                                            ctx.controller.dismiss();
                                            setNotice(null);
                                            setDraft(null);
                                            setEditor(true);
                                        }}
                                    >
                                        {t("新增网站支出", "New website expense")}
                                    </button>
                                )}
                            </div>
                            {editor && (
                                <ExpenseEditor
                                    key={draft?.id ?? "manual"}
                                    {...{ ctx, draft }}
                                    {...directory.data}
                                    onCancel={() => {
                                        setEditor(false);
                                        setDraft(null);
                                    }}
                                    onPosted={posted}
                                />
                            )}
                            <ExpenseHistory ctx={ctx} {...directory.data} revision={revision} />
                        </>
                    )}
                </>
            )}
        </section>
    );
}
