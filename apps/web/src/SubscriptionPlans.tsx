import { useState } from "react";
import {
    availableLogin,
    Field,
    LedgerSelect,
    ToolPicker,
    stateLabel,
    translator,
    useTools,
} from "./website-ui";
import { businessError } from "./business-errors";
import type { Context, Login, Site, Schema } from "./website-ui";
import type { WebsiteSave } from "./WebsiteWorkspace";
import type { Draft } from "./WebsiteSpending";
export type Plan = Schema["ExpensePlanView"];
const kinds = {
    server: ["服务器", "Server"],
    domain: ["域名", "Domain"],
    software: ["软件订阅", "Software subscription"],
    annual_review: ["年审", "Annual review"],
    address: ["地址续费", "Address renewal"],
    secretary: ["秘书费", "Secretarial fee"],
    other: ["其他", "Other"],
} as const;
type Props = {
    ctx: Context;
    sites: Site[];
    logins: Login[];
    plans: Plan[];
    drafts: Draft[];
    busy: boolean;
    save: WebsiteSave;
    onConfirm: (d: Draft) => void;
};
function PlanForm({
    ctx,
    sites,
    logins,
    plan,
    save,
    busy,
    close,
}: Pick<Props, "ctx" | "sites" | "logins" | "save" | "busy"> & {
    plan: Plan | null;
    close: () => void;
}) {
    const ledger = ctx.entity.ledger.id,
        t = translator(ctx.locale);
    const [id] = useState(() => plan?.id ?? crypto.randomUUID());
    const [title, setTitle] = useState(plan?.title ?? ""),
        [type, setType] = useState<keyof typeof kinds>(plan?.item_type ?? "software");
    const freq = plan?.interval_months ?? 1;
    const [interval, setInterval] = useState(
            [0, 1, 3, 12].includes(freq) ? String(freq) : "custom",
        ),
        [months, setMonths] = useState(String(freq || 2));
    const [date, setDate] = useState(plan?.anchor_date ?? new Date().toLocaleDateString("sv-SE"));
    const [days, setDays] = useState(plan?.reminder_days.join(",") ?? "7,0"),
        [auto, setAuto] = useState(plan?.auto_generate ?? false);
    const [loginId, setLogin] = useState(plan?.website_account_id ?? ""),
        [payer, setPayer] = useState(plan?.payer_ledger_id ?? ledger);
    const [tool, setTool] = useState(plan?.payment_tool_id ?? ""),
        [category, setCategory] = useState(plan?.category_id ?? "");
    const [original, setOriginal] = useState(
            plan?.original_asset_id ?? ctx.entity.ledger.base_asset_id,
        ),
        [booked, setBooked] = useState(plan?.booked_asset_id ?? ctx.entity.ledger.base_asset_id);
    const [estimate, setEstimate] = useState(plan?.estimated_amount ?? ""),
        [email, setEmail] = useState(plan?.email_recipient ?? "");
    const [error, setError] = useState(false);
    const options = useTools(ctx, payer);
    const selectLogin = (id: string) => {
        setLogin(id);
        const b = logins.find((l) => l.id === id)?.current_binding;
        setPayer(b?.payer_ledger_id ?? ledger);
        setTool(b?.payment_tool_id ?? "");
    };
    const assets = (value: string, change: (v: string) => void, label: string, ids?: string[]) => (
        <Field label={label}>
            <select value={value} onChange={(e) => change(e.target.value)}>
                <option value="">—</option>
                {(
                    ids ??
                    ctx.assets
                        .filter((a) => a.enabled || a.asset_id === value)
                        .map((a) => a.asset_id)
                ).map((id) => (
                    <option key={id}>{id}</option>
                ))}
            </select>
        </Field>
    );
    const formTitle = plan
        ? t("编辑周期事项", "Edit scheduled item")
        : t("新增周期事项", "New scheduled item");
    return (
        <form
            aria-label={formTitle}
            onSubmit={(e) => {
                e.preventDefault();
                if (!/^\s*\d+(?:\s*[,，]\s*\d+)*\s*$/u.test(days)) {
                    setError(true);
                    return;
                }
                setError(false);
                const body = {
                    ...(plan ? { expected_version: plan.version } : { id }),
                    title: title.trim(),
                    item_type: type,
                    anchor_date: date,
                    interval_months: parseInt(interval === "custom" ? months : interval, 10),
                    reminder_days: [...new Set(days.split(/[,，]/u).map((v) => parseInt(v, 10)))],
                    auto_generate: auto,
                    website_account_id: loginId || null,
                    payer_ledger_id: payer,
                    payment_tool_id: tool || null,
                    category_id: category || null,
                    original_asset_id:
                        original || (estimate ? ctx.entity.ledger.base_asset_id : null),
                    booked_asset_id: booked || null,
                    estimated_amount: estimate || null,
                    email_recipient: email || null,
                    locale: plan?.locale ?? ctx.locale,
                };
                void save(
                    "expense-plans" + (plan ? "/" + id : ""),
                    body,
                    plan ? "PUT" : "POST",
                    close,
                );
            }}
        >
            <fieldset disabled={busy || ctx.entity.archived}>
                <legend>{formTitle}</legend>
                <div className="form-grid">
                    <Field label={t("事项标题", "Item title")}>
                        <input
                            required
                            maxLength={160}
                            value={title}
                            onChange={(e) => setTitle(e.target.value)}
                        />
                    </Field>
                    <Field label={t("事项类型", "Item type")}>
                        <select
                            value={type}
                            onChange={(e) => setType(e.target.value as keyof typeof kinds)}
                        >
                            {Object.entries(kinds).map(([v, l]) => (
                                <option key={v} value={v}>
                                    {l[ctx.locale === "zh" ? 0 : 1]}
                                </option>
                            ))}
                        </select>
                    </Field>
                    <Field label={t("首次计划日", "First planned date")}>
                        <input
                            type="date"
                            required
                            value={date}
                            onChange={(e) => setDate(e.target.value)}
                        />
                    </Field>
                    <Field label={t("重复周期", "Frequency")}>
                        <select value={interval} onChange={(e) => setInterval(e.target.value)}>
                            {[
                                ["0", t("一次性", "Once")],
                                ["1", t("每月", "Monthly")],
                                ["3", t("每季", "Quarterly")],
                                ["12", t("每年", "Annually")],
                                ["custom", t("每 N 月", "Every N months")],
                            ].map(([v, n]) => (
                                <option key={v} value={v}>
                                    {n}
                                </option>
                            ))}
                        </select>
                    </Field>
                    {interval === "custom" && (
                        <Field label={t("月数", "Months apart")}>
                            <input
                                required
                                type="number"
                                min={1}
                                max={120}
                                value={months}
                                onChange={(e) => setMonths(e.target.value)}
                            />
                        </Field>
                    )}
                    <Field
                        label={t(
                            "提前天数（0 为到期日）",
                            "Reminder days before due (0 = due day)",
                        )}
                    >
                        <input required value={days} onChange={(e) => setDays(e.target.value)} />
                    </Field>
                    <Field label={t("提醒邮箱（可选）", "Reminder email (optional)")}>
                        <input
                            type="email"
                            autoComplete="off"
                            value={email}
                            onChange={(e) => setEmail(e.target.value)}
                        />
                    </Field>
                    <Field label={t("网站账号", "Website account")}>
                        <select value={loginId} onChange={(e) => selectLogin(e.target.value)}>
                            <option value="">—</option>
                            {logins
                                .filter(
                                    (l) => (plan && l.id === loginId) || availableLogin(l, sites),
                                )
                                .map((l) => (
                                    <option key={l.id} value={l.id}>
                                        {sites.find((s) => s.id === l.website_id)?.name} ·{" "}
                                        {l.identifier}
                                    </option>
                                ))}
                        </select>
                    </Field>
                    <LedgerSelect
                        ctx={ctx}
                        value={payer}
                        change={(id) => {
                            setPayer(id);
                            setTool("");
                        }}
                        label={t("付款方账本", "Payer ledger")}
                    />
                    <ToolPicker
                        required={false}
                        ctx={ctx}
                        tools={options.data?.filter((a) => !a.archived) ?? []}
                        value={tool}
                        change={setTool}
                        label={t("支付工具", "Payment tool")}
                    />
                    <Field label={t("费用分类", "Expense category")}>
                        <select value={category} onChange={(e) => setCategory(e.target.value)}>
                            <option value="">—</option>
                            {ctx.categories
                                .filter((c) => !c.archived && c.kind === "expense")
                                .map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {ctx.locale === "en" ? c.name_en || c.name : c.name}
                                    </option>
                                ))}
                        </select>
                    </Field>
                    {assets(original, setOriginal, t("原币", "Original currency"))}
                    <Field label={t("预估金额", "Estimated amount")}>
                        <input
                            inputMode="decimal"
                            value={estimate}
                            onChange={(e) => setEstimate(e.target.value)}
                        />
                    </Field>
                    {assets(
                        booked,
                        setBooked,
                        t("入账币种", "Charged currency"),
                        options.data?.find((a) => a.id === tool)?.asset_ids,
                    )}
                </div>
                <label>
                    <input
                        type="checkbox"
                        checked={auto}
                        onChange={(e) => setAuto(e.target.checked)}
                    />{" "}
                    {t("每次到期生成待确认支出", "Create a pending charge on each due date")}
                </label>
                <p className="help-text">
                    {auto
                        ? t("核对实际扣款后方可入账。", "Review the actual charge before posting.")
                        : t("只发送到期提醒。", "Send reminders only.")}
                </p>
                {error && (
                    <p role="alert">
                        {t(
                            "请用逗号分隔非负整天数。",
                            "Enter whole, nonnegative days separated by commas.",
                        )}
                    </p>
                )}
                {Boolean(options.error) && (
                    <p role="alert">{businessError(options.error, ctx.locale)}</p>
                )}
                <div className="mini-actions">
                    {tool && options.data && !options.data.some((a) => a.id === tool) && (
                        <p role="alert">
                            {t(
                                "此支付工具暂不可用，请选择其他工具或留空。",
                                "Choose an available tool or clear the selection.",
                            )}
                        </p>
                    )}
                    <button
                        className="primary-button"
                        disabled={!!tool && !options.data?.some((a) => a.id === tool)}
                    >
                        {t("保存事项", "Save item")}
                    </button>
                    <button type="button" onClick={close}>
                        {t("取消", "Cancel")}
                    </button>
                </div>
            </fieldset>
        </form>
    );
}
export function SubscriptionPlans({
    ctx,
    plans,
    drafts,
    sites,
    logins,
    save,
    busy,
    onConfirm,
}: Props) {
    const [edit, setEdit] = useState<{ plan: Plan | null } | null>(null),
        [decision, setDecision] = useState<{ plan: Plan; status: string } | null>(null),
        [deferDate, setDeferDate] = useState(""),
        [skip, setSkip] = useState<Draft | null>(null),
        [history, setHistory] = useState(false);
    const t = translator(ctx.locale),
        inactive = busy || ctx.entity.archived;
    return (
        <>
            <div className="section-heading">
                <h2>{t("订阅与周期事项", "Subscriptions and scheduled items")}</h2>
                <button disabled={inactive} onClick={() => setEdit({ plan: null })}>
                    {t("新增周期事项", "New scheduled item")}
                </button>
            </div>
            {edit && (
                <PlanForm
                    key={edit.plan?.id ?? "new"}
                    {...{ ctx, sites, logins, save, busy }}
                    plan={edit.plan}
                    close={() => setEdit(null)}
                />
            )}
            {plans.map((p) => (
                <article key={p.id} className="site-record">
                    <h3>
                        {p.title} · {stateLabel(t, p.status)}
                    </h3>
                    <p>
                        {p.status === "deferred"
                            ? t("延期复核日", "Deferred review date") + " " + p.defer_until
                            : p.next_due_date &&
                              (p.status === "paused"
                                  ? t("原计划日", "Original schedule")
                                  : t("下期", "Next due")) +
                                  " " +
                                  p.next_due_date}{" "}
                        ·{" "}
                        {p.interval_months === 0
                            ? t("一次性", "One-time")
                            : t("每", "Every") +
                              " " +
                              p.interval_months +
                              " " +
                              t("月", "months")}{" "}
                        ·{" "}
                        {p.auto_generate
                            ? t("生成待确认支出", "Generates pending charges")
                            : t("仅提醒", "Reminders only")}
                    </p>
                    <div className="mini-actions">
                        {p.status !== "cancelled" && p.status !== "finished" && (
                            <>
                                <button disabled={inactive} onClick={() => setEdit({ plan: p })}>
                                    {t("编辑事项", "Edit item")}
                                </button>
                                {(p.status === "active"
                                    ? ["paused", "deferred", "cancelled"]
                                    : ["active", "cancelled"]
                                ).map((s) => (
                                    <button
                                        key={s}
                                        disabled={inactive}
                                        onClick={() => {
                                            setDecision({ plan: p, status: s });
                                            setDeferDate("");
                                        }}
                                    >
                                        {s === "active"
                                            ? t("恢复", "Resume")
                                            : s === "paused"
                                              ? t("暂停", "Pause")
                                              : s === "deferred"
                                                ? t("延期", "Defer")
                                                : t("取消事项", "Cancel item")}
                                    </button>
                                ))}
                            </>
                        )}
                    </div>
                </article>
            ))}
            {!plans.length && (
                <p>{t("尚未登记订阅或周期事项。", "No subscriptions or scheduled items yet.")}</p>
            )}
            {decision && (
                <form
                    onSubmit={(e) => {
                        e.preventDefault();
                        void save(
                            `expense-plans/${decision.plan.id}/state`,
                            {
                                expected_version: decision.plan.version,
                                status: decision.status,
                                ...(decision.status === "deferred"
                                    ? { defer_until: deferDate }
                                    : {}),
                            },
                            "POST",
                            () => setDecision(null),
                        );
                    }}
                >
                    <fieldset disabled={inactive}>
                        <legend>
                            {decision.plan.title} · {stateLabel(t, decision.status)}
                        </legend>
                        {decision.status === "deferred" && (
                            <Field label={t("延期至", "Defer until")}>
                                <input
                                    type="date"
                                    required
                                    value={deferDate}
                                    onChange={(e) => setDeferDate(e.target.value)}
                                />
                            </Field>
                        )}
                        <p>
                            {t(
                                "已到期的扣款按原资料生成草稿。暂停或延期期间停止生成；手动恢复时从当日或下一个原计划日继续。已生成草稿仍需逐笔核对。",
                                "Due occurrences are captured under their original terms. Pausing or deferring stops generation. Resume manually on or after the review date to continue from today or the next scheduled date. Review existing drafts individually.",
                            )}
                        </p>
                        <div className="mini-actions">
                            <button>{t("确认状态变更", "Confirm status change")}</button>
                            <button type="button" onClick={() => setDecision(null)}>
                                {t("返回", "Back")}
                            </button>
                        </div>
                    </fieldset>
                </form>
            )}
            <div className="section-heading">
                <h3>{t("待确认扣款", "Pending charges")}</h3>
                <label>
                    <input
                        type="checkbox"
                        checked={history}
                        onChange={(e) => setHistory(e.target.checked)}
                    />{" "}
                    {t("包含已处理", "Include processed")}
                </label>
            </div>
            {drafts
                .filter((d) => history || d.status === "pending")
                .map((d) => (
                    <article key={d.id} className="site-record">
                        <strong>
                            {d.title} · {d.due_date}
                        </strong>
                        <p>
                            {stateLabel(t, d.status)} · {d.estimated_amount ?? "—"}{" "}
                            {d.original_asset_id}
                        </p>
                        {d.status === "pending" && (
                            <div className="mini-actions">
                                <button disabled={inactive} onClick={() => onConfirm(d)}>
                                    {t("核对扣款", "Review charge")}
                                </button>
                                <button disabled={inactive} onClick={() => setSkip(d)}>
                                    {t("未扣款", "Not charged")}
                                </button>
                            </div>
                        )}
                    </article>
                ))}
            {!drafts.some((d) => history || d.status === "pending") && (
                <p>{t("暂无待处理扣款。", "There are no charges to review.")}</p>
            )}
            {skip && (
                <fieldset>
                    <legend>{skip.title}</legend>
                    <p>
                        {t(
                            "本期将标记为未扣款，实际支出保持不变。",
                            "Mark this occurrence as not charged. Actual spending stays unchanged.",
                        )}
                    </p>
                    <div className="mini-actions">
                        <button
                            disabled={inactive}
                            onClick={() =>
                                void save(
                                    `expense-drafts/${skip.id}/not-charged`,
                                    { expected_version: skip.version },
                                    "POST",
                                    () => setSkip(null),
                                )
                            }
                        >
                            {t("确认未扣款", "Confirm not charged")}
                        </button>
                        <button onClick={() => setSkip(null)}>{t("返回", "Back")}</button>
                    </div>
                </fieldset>
            )}
        </>
    );
}
