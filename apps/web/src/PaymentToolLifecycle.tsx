import { useState } from "react";
import { businessError } from "./business-errors";
import { readJson } from "./api";
import {
    Field,
    ToolPicker,
    endpoint,
    rows,
    stateLabel,
    timestamp,
    translator,
    useRead,
    useTools,
} from "./website-ui";
import type { Context, Impact, Login, Site } from "./website-ui";
import type { WebsiteSave } from "./WebsiteWorkspace";

function Review({
    ctx,
    id,
    save,
    busy,
    revision,
}: {
    ctx: Context;
    id: string;
    save: WebsiteSave;
    busy: boolean;
    revision: number;
}) {
    const t = translator(ctx.locale),
        ledger = ctx.entity.ledger.id;
    const [status, setStatus] = useState("disabled"),
        [reason, setReason] = useState(""),
        [replacement, replace] = useState("");
    const [confirm, setConfirm] = useState(false);
    const alternatives = useTools(ctx, ledger);
    const impact = useRead(
        [ledger, id, revision].join(":"),
        async (signal) => {
            const facts = await readJson<Impact>(
                endpoint(ledger, `payment-tools/${id}/impact`),
                signal,
            );
            const ledgers = [...new Set(facts.bindings.map((b) => b.ledger_id))];
            const labels = new Map<string, string>();
            await Promise.all(
                ledgers.map(async (linked) => {
                    const [sites, logins] = await Promise.all([
                        rows<Site>(linked, "websites", signal),
                        rows<Login>(linked, "website-accounts", signal),
                    ]);
                    for (const l of logins)
                        labels.set(
                            l.id,
                            [sites.find((s) => s.id === l.website_id)?.name, l.identifier].join(
                                " · ",
                            ),
                        );
                }),
            );
            return { facts, labels };
        },
        ctx.onUnauthorized,
    );
    if (impact.error) return <p role="alert">{businessError(impact.error, ctx.locale)}</p>;
    if (!impact.data)
        return <p role="status">{t("正在读取影响范围…", "Loading affected records…")}</p>;
    const { facts, labels } = impact.data;
    const none = t("无", "None");
    const selectTool = (id: string) => ctx.accounts.find((a) => a.id === id)?.name ?? id;
    return (
        <>
            <p>
                {t("当前状态", "Current status")} · <strong>{stateLabel(t, facts.status)}</strong>
            </p>
            {facts.expires_on && (
                <p>
                    {t("卡片有效期至", "Card valid through")} · {facts.expires_on}
                    {facts.naturally_expired &&
                        " · " + t("已过卡片有效期", "Expired under the card terms")}
                </p>
            )}
            {Boolean(alternatives.error) && (
                <p role="alert">{businessError(alternatives.error, ctx.locale)}</p>
            )}
            <h3>{t("变更影响", "Impact review")}</h3>
            <fieldset>
                <legend>{t("当前绑定", "Current bindings")}</legend>
                {facts.bindings.length
                    ? facts.bindings.map((b) => (
                          <span key={b.id}>
                              {ctx.entities.find((e) => e.ledger.id === b.ledger_id)?.name} ·{" "}
                              {labels.get(b.website_account_id) ?? b.website_account_id}
                          </span>
                      ))
                    : none}
            </fieldset>
            <fieldset>
                <legend>{t("有效订阅", "Active subscriptions")}</legend>
                {facts.active_subscriptions.length
                    ? facts.active_subscriptions.map((x) => (
                          <span key={x.id}>
                              {x.title}
                              {x.overdue_drafts > 0 &&
                                  " · " +
                                      t("旧工具待补草稿", "Due drafts on old tool") +
                                      " " +
                                      x.overdue_drafts}
                          </span>
                      ))
                    : none}
            </fieldset>
            <fieldset>
                <legend>
                    {t("保留原工具的事项与草稿", "Items and drafts retaining their tool")}
                </legend>
                {facts.preserved_subscriptions.map((x) => (
                    <span key={x.id}>
                        {x.title} · {stateLabel(t, x.status)}
                    </span>
                ))}
                {facts.pending_drafts.map((x) => (
                    <span key={x.id}>
                        {x.title} · {t("待确认", "Pending")}
                    </span>
                ))}
                {!facts.preserved_subscriptions.length && !facts.pending_drafts.length && none}
            </fieldset>
            <details>
                <summary>{t("状态变更记录", "Status history")}</summary>
                {facts.history.map((h) => (
                    <p key={h.id}>
                        {timestamp(h.changed_at, ctx.locale)} · {stateLabel(t, h.status)} ·{" "}
                        {h.reason}{" "}
                        {h.replacement_tool_id && " → " + selectTool(h.replacement_tool_id)}
                    </p>
                ))}
            </details>
            <form
                onSubmit={(e) => {
                    e.preventDefault();
                    if (!confirm) {
                        setConfirm(true);
                        return;
                    }
                    void save(
                        `payment-tools/${id}/lifecycle`,
                        {
                            status,
                            reason: reason.trim(),
                            preview_token: facts.preview_token,
                            replacement_tool_id: replacement || null,
                        },
                        "POST",
                        () => {
                            setConfirm(false);
                            setReason("");
                            replace("");
                        },
                    );
                }}
            >
                <fieldset disabled={busy || ctx.entity.archived}>
                    <legend>{t("更改支付工具", "Change payment tool")}</legend>
                    <div className="form-grid">
                        <Field label={t("新状态", "New status")}>
                            <select
                                disabled={confirm}
                                value={status}
                                onChange={(e) => setStatus(e.target.value)}
                            >
                                {["active", "frozen", "lost", "disabled", "closed", "expired"].map(
                                    (s) => (
                                        <option key={s} value={s}>
                                            {stateLabel(t, s)}
                                        </option>
                                    ),
                                )}
                            </select>
                        </Field>
                        {!confirm && (
                            <ToolPicker
                                ctx={ctx}
                                required={false}
                                tools={(alternatives.data ?? []).filter((a) => a.id !== id)}
                                value={replacement}
                                change={replace}
                                label={t("替代工具（可选）", "Replacement tool (optional)")}
                            />
                        )}
                        <Field label={t("变更原因", "Reason for change")}>
                            <input
                                required
                                value={reason}
                                disabled={confirm}
                                onChange={(e) => setReason(e.target.value)}
                                maxLength={500}
                            />
                        </Field>
                    </div>
                    {confirm && (
                        <p>
                            {stateLabel(t, status)} ·{" "}
                            {replacement
                                ? selectTool(replacement)
                                : t("无替代工具", "No replacement tool")}{" "}
                            ·{" "}
                            {t(
                                "有效订阅和当前绑定将依上方清单处理。已入账支出和已生成草稿保留原付款信息。",
                                "The active subscriptions and bindings listed above are affected. Posted expenses and existing drafts retain their original payment information.",
                            )}
                        </p>
                    )}
                    <div className="mini-actions">
                        <button
                            className="primary-button"
                            disabled={status === facts.status && !replacement}
                        >
                            {confirm
                                ? t("确认此变更", "Confirm change")
                                : t("复核变更", "Review change")}
                        </button>
                        {confirm && (
                            <button type="button" onClick={() => setConfirm(false)}>
                                {t("返回编辑", "Back to edit")}
                            </button>
                        )}
                    </div>
                </fieldset>
            </form>
        </>
    );
}
export function PaymentToolLifecycle({
    ctx,
    save,
    busy,
    revision,
}: {
    ctx: Context;
    save: WebsiteSave;
    busy: boolean;
    revision: number;
}) {
    const [id, select] = useState("");
    const t = translator(ctx.locale);
    return (
        <>
            <h2>{t("支付工具生命周期", "Payment tool lifecycle")}</h2>
            <ToolPicker
                ctx={ctx}
                tools={ctx.accounts}
                value={id}
                change={select}
                label={t("查看支付工具", "Inspect payment tool")}
            />
            {id && (
                <button
                    type="button"
                    disabled={busy || ctx.entity.archived}
                    onClick={() => {
                        const a = ctx.accounts.find((x) => x.id === id);
                        if (a) ctx.editTool(a);
                    }}
                >
                    {t("编辑支付工具资料", "Edit payment tool details")}
                </button>
            )}
            {id && <Review key={id} {...{ ctx, id, save, busy, revision }} />}
            <p className="help-text">
                {t(
                    "信用卡的还款日、年费和到期日可在账户编辑抽屉维护。刷卡已记支出时，以转账登记还款。",
                    "Set the payment day, annual fee and expiry in the account editor. Record a card repayment as a transfer when the purchase was already expensed.",
                )}
            </p>
        </>
    );
}
