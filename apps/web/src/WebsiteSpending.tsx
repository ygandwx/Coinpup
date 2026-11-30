import { useState, useSyncExternalStore } from "react";
import { businessError } from "./business-errors";
import { DisplayAmount } from "./DisplayAmount";
import { listCategories } from "./ledger-api";
import type { ChargeBody, ChargeReceipt } from "./pending-website-expense";
import {
    availableLogin,
    Field,
    LedgerSelect,
    ToolPicker,
    rows,
    pages,
    translator,
    useRead,
    useTools,
} from "./website-ui";
import type { Context, Login, Site, Schema } from "./website-ui";

export type Draft = Schema["ExpenseDraftView"];
const today = () => new Date().toLocaleDateString("sv-SE");
export function ExpenseEditor({
    ctx,
    logins,
    sites,
    draft,
    onCancel,
    onPosted,
}: {
    ctx: Context;
    logins: Login[];
    sites: Site[];
    draft: Draft | null;
    onCancel: () => void;
    onPosted: () => void;
}) {
    const ledger = ctx.entity.ledger.id,
        t = translator(ctx.locale);
    const [loginId, setLogin] = useState(draft?.website_account_id ?? "");
    const [payer, setPayer] = useState(draft?.payer_ledger_id ?? ledger),
        [beneficiary, setBeneficiary] = useState(ledger);
    const [tool, setTool] = useState(draft?.payment_tool_id ?? ""),
        [category, setCategory] = useState(draft?.category_id ?? "");
    const [originalAsset, setOriginalAsset] = useState(
        draft?.original_asset_id ?? ctx.entity.ledger.base_asset_id,
    );
    const [bookedAsset, setBookedAsset] = useState(
        draft?.booked_asset_id ?? ctx.entity.ledger.base_asset_id,
    );
    const [original, setOriginal] = useState(draft?.estimated_amount ?? "");
    const [booked, setBooked] = useState(
        draft?.booked_asset_id === draft?.original_asset_id ? (draft?.estimated_amount ?? "") : "",
    );
    const [fee, setFee] = useState("0"),
        [date, setDate] = useState(draft?.due_date ?? today());
    const [error, setError] = useState<unknown>(),
        [review, setReview] = useState<ChargeBody | null>(null);
    const result = useSyncExternalStore(ctx.controller.subscribe, ctx.controller.getSnapshot);
    const tools = useTools(
        ctx,
        payer,
        draft?.payer_ledger_id === payer ? draft.payment_tool_id : null,
    );
    const categories = useRead(
        beneficiary,
        (s) =>
            beneficiary === ledger
                ? Promise.resolve(ctx.categories)
                : pages((offset) => listCategories(beneficiary, { limit: 100, offset }, s)),
        ctx.onUnauthorized,
    );
    const login = logins.find((l) => l.id === loginId),
        website = sites.find((s) => s.id === login?.website_id);
    const changeLogin = (id: string) => {
        const l = logins.find((x) => x.id === id);
        setLogin(id);
        setPayer(l?.current_binding?.payer_ledger_id ?? ledger);
        setTool(l?.current_binding?.payment_tool_id ?? "");
        setBeneficiary(ledger);
        setCategory("");
    };
    const selectAsset = (
        value: string,
        set: (v: string) => void,
        label: string,
        available: string[],
    ) => (
        <Field label={label}>
            <select value={value} required onChange={(e) => set(e.target.value)}>
                <option value="">—</option>
                {Array.from(new Set([value, ...available]))
                    .filter(Boolean)
                    .map((id) => (
                        <option key={id} disabled={!available.includes(id)}>
                            {id}
                        </option>
                    ))}
            </select>
        </Field>
    );
    const currentTool = tools.data?.find((x) => x.id === tool);
    const options = ctx.assets.filter((a) => a.enabled).map((a) => a.asset_id);
    const lock = ["unknown", "submitting", "auth-required"].includes(result.status);
    return (
        <form
            aria-label={
                draft
                    ? t("确认待扣支出", "Confirm pending charge")
                    : t("网站支出", "Website expense")
            }
            onSubmit={(e) => {
                e.preventDefault();
                setError(null);
                if (!review) {
                    setReview({
                        id: crypto.randomUUID(),
                        website_account_id: loginId || null,
                        payer_ledger_id: payer,
                        beneficiary_ledger_id: beneficiary,
                        payment_tool_id: tool,
                        category_id: category,
                        transaction_date: date,
                        original_asset_id: originalAsset,
                        original_amount: original,
                        booked_asset_id: bookedAsset,
                        booked_amount: booked,
                        fee_amount: fee || "0",
                        ...(draft ? { expected_version: draft.version } : {}),
                    });
                    return;
                }
                void ctx.controller
                    .post(
                        ctx.session,
                        ledger,
                        draft?.id ?? null,
                        review,
                        ctx.assets.find((a) => a.asset_id === originalAsset)?.scale ?? -1,
                        ctx.assets.find((a) => a.asset_id === bookedAsset)?.scale ?? -1,
                        website?.id ?? null,
                    )
                    .then(() => {
                        if (ctx.controller.getSnapshot().status === "confirmed") onPosted();
                    })
                    .catch(setError);
            }}
        >
            <fieldset disabled={ctx.entity.archived || lock}>
                <legend>{draft ? draft.title : t("登记网站支出", "Record website expense")}</legend>
                <fieldset disabled={!!review}>
                    <div className="form-grid">
                        <Field label={t("网站账号", "Website account")}>
                            <select
                                required={!draft}
                                disabled={!!draft}
                                value={loginId}
                                onChange={(e) => changeLogin(e.target.value)}
                            >
                                <option value="">{t("未指定", "Unassigned")}</option>
                                {logins
                                    .filter(
                                        (l) =>
                                            (draft && l.id === loginId) || availableLogin(l, sites),
                                    )
                                    .map((l) => (
                                        <option key={l.id} value={l.id}>
                                            {sites.find((s) => s.id === l.website_id)?.name} ·{" "}
                                            {l.identifier}
                                        </option>
                                    ))}
                            </select>
                        </Field>
                        {website && (
                            <p>
                                {t("网站", "Website")} · {website.name}
                            </p>
                        )}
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
                            ctx={ctx}
                            tools={tools.data?.filter((a) => !a.archived) ?? []}
                            value={tool}
                            change={setTool}
                            label={t("支付工具", "Payment tool")}
                        />
                        <LedgerSelect
                            ctx={ctx}
                            value={beneficiary}
                            change={(id) => {
                                setBeneficiary(id);
                                setCategory("");
                            }}
                            label={t("费用归属账本", "Beneficiary ledger")}
                        />
                        <Field label={t("费用分类", "Expense category")}>
                            <select
                                required
                                value={category}
                                onChange={(e) => setCategory(e.target.value)}
                            >
                                <option value="">—</option>
                                {categories.data
                                    ?.filter((c) => c.kind === "expense" && !c.archived)
                                    .map((c) => (
                                        <option key={c.id} value={c.id}>
                                            {ctx.locale === "en" ? c.name_en || c.name : c.name}
                                        </option>
                                    ))}
                            </select>
                        </Field>
                        <Field label={t("交易日期", "Transaction date")}>
                            <input
                                type="date"
                                required
                                value={date}
                                onChange={(e) => setDate(e.target.value)}
                            />
                        </Field>
                        {selectAsset(
                            originalAsset,
                            setOriginalAsset,
                            t("原币", "Original currency"),
                            options,
                        )}
                        <Field label={t("原币金额", "Original amount")}>
                            <input
                                required
                                inputMode="decimal"
                                value={original}
                                onChange={(e) => {
                                    const v = e.target.value;
                                    setOriginal(v);
                                    if (
                                        originalAsset === bookedAsset &&
                                        (booked === "" || booked === original)
                                    )
                                        setBooked(v);
                                }}
                            />
                        </Field>
                        {selectAsset(
                            bookedAsset,
                            setBookedAsset,
                            t("入账币种", "Charged currency"),
                            currentTool?.asset_ids ?? options,
                        )}
                        <Field label={t("实际扣款本金", "Actual charge before fees")}>
                            <input
                                required
                                inputMode="decimal"
                                value={booked}
                                onChange={(e) => setBooked(e.target.value)}
                            />
                        </Field>
                        <Field label={t("手续费（入账币种）", "Fee in charged currency")}>
                            <input
                                inputMode="decimal"
                                value={fee}
                                onChange={(e) => setFee(e.target.value)}
                            />
                        </Field>
                    </div>
                </fieldset>
                {payer !== beneficiary && (
                    <p>
                        {t(
                            "跨主体支出将登记为代付，费用归属受益方。",
                            "This charge uses an interledger advance. The expense belongs to the beneficiary.",
                        )}
                    </p>
                )}
                {tool && tools.data && !currentTool && (
                    <p role="alert">
                        {t(
                            "此工具暂不可用，请选择实际付款工具。",
                            "This tool is unavailable. Select the tool used for this charge.",
                        )}
                    </p>
                )}
                {currentTool && !currentTool.asset_ids.includes(bookedAsset) && (
                    <p role="alert">
                        {t(
                            "请选择该账户支持的入账币种。",
                            "Choose a charged currency supported by this tool.",
                        )}
                    </p>
                )}
                {tools.error || categories.error ? (
                    <p role="alert">{businessError(tools.error || categories.error, ctx.locale)}</p>
                ) : null}
                {error ? <p role="alert">{businessError(error, ctx.locale)}</p> : null}
                {review && (
                    <p>
                        {t(
                            "将按以上原币、实际扣款和手续费登记。",
                            "Check the original amount, actual charge and fee before posting.",
                        )}
                    </p>
                )}
                <div className="mini-actions">
                    <button
                        className="primary-button"
                        disabled={
                            !currentTool?.asset_ids.includes(bookedAsset) ||
                            !options.includes(originalAsset) ||
                            !options.includes(bookedAsset) ||
                            !category ||
                            (!draft && !loginId)
                        }
                    >
                        {review
                            ? t("确认入账", "Confirm posting")
                            : t("复核支出", "Review expense")}
                    </button>
                    <button type="button" onClick={() => (review ? setReview(null) : onCancel())}>
                        {review ? t("返回编辑", "Back to edit") : t("取消", "Cancel")}
                    </button>
                </div>
            </fieldset>
        </form>
    );
}
export function ExpenseHistory({
    ctx,
    logins,
    sites,
    revision,
}: {
    ctx: Context;
    logins: Login[];
    sites: Site[];
    revision: number;
}) {
    const [site, setSite] = useState(""),
        [login, setLogin] = useState(""),
        [tool, setTool] = useState("");
    const ledger = ctx.entity.ledger.id,
        t = translator(ctx.locale);
    const catalog = useRead(
        ledger + ":" + revision,
        (s) => rows<ChargeReceipt>(ledger, "website-expenses", s),
        ctx.onUnauthorized,
    );
    const payerIds = [...new Set(catalog.data?.map((r) => r.payer_ledger_id) ?? [])]
        .sort()
        .join(",");
    const tools = useRead(
        ledger + ":" + payerIds,
        async (s) => [
            ...new Map(
                (
                    await Promise.all(
                        [...new Set([ledger, ...payerIds.split(",").filter(Boolean)])].map((id) =>
                            rows<Context["accounts"][number]>(
                                id,
                                "accounts?include_archived=true",
                                s,
                            ),
                        ),
                    )
                )
                    .flat()
                    .map((a) => [a.id, a]),
            ).values(),
        ],
        ctx.onUnauthorized,
    );
    const query = new URLSearchParams();
    if (site) query.set("website_id", site);
    if (login) query.set("website_account_id", login);
    if (tool) query.set("payment_tool_id", tool);
    const filtered = useRead(
        [ledger, query.toString(), revision].join(":"),
        (s) =>
            query.size
                ? rows<ChargeReceipt>(ledger, "website-expenses?" + query, s)
                : Promise.resolve(null),
        ctx.onUnauthorized,
    );
    const data = query.size ? filtered.data : catalog.data;
    return (
        <>
            <h3>{t("已入账网站支出", "Posted website expenses")}</h3>
            <div className="form-grid">
                <Field label={t("筛选网站", "Filter by website")}>
                    <select
                        value={site}
                        onChange={(e) => {
                            setSite(e.target.value);
                            setLogin("");
                        }}
                    >
                        <option value="">{t("全部网站", "All websites")}</option>
                        {sites.map((x) => (
                            <option key={x.id} value={x.id}>
                                {x.name}
                            </option>
                        ))}
                    </select>
                </Field>
                <Field label={t("筛选账号", "Filter by website account")}>
                    <select value={login} onChange={(e) => setLogin(e.target.value)}>
                        <option value="">{t("全部账号", "All logins")}</option>
                        {logins
                            .filter((l) => !site || l.website_id === site)
                            .map((l) => (
                                <option key={l.id} value={l.id}>
                                    {l.identifier}
                                </option>
                            ))}
                    </select>
                </Field>
                <ToolPicker
                    ctx={ctx}
                    tools={tools.data ?? []}
                    label={t("筛选支付工具", "Filter by payment tool")}
                    value={tool}
                    change={setTool}
                />
            </div>
            {filtered.error || catalog.error || tools.error ? (
                <p role="alert">
                    {businessError(filtered.error || catalog.error || tools.error, ctx.locale)}
                </p>
            ) : null}
            {data?.map((r) => (
                <article className="site-record" key={r.id}>
                    <strong>
                        {r.transaction_date} ·{" "}
                        {sites.find((x) => x.id === r.website_id)?.name ??
                            t("周期支出", "Scheduled expense")}
                    </strong>
                    <p>
                        {logins.find((l) => l.id === r.website_account_id)?.identifier} ·{" "}
                        {tools.data?.find((a) => a.id === r.payment_tool_id)?.name ??
                            r.payment_tool_id}
                    </p>
                    <div>
                        {t("原币", "Original")}{" "}
                        <DisplayAmount
                            amount={r.original_amount}
                            assetId={r.original_asset_id}
                            locale={ctx.locale}
                        />{" "}
                        {r.original_asset_id} · {t("扣款", "Charged")}{" "}
                        <DisplayAmount
                            amount={r.booked_amount}
                            assetId={r.booked_asset_id}
                            locale={ctx.locale}
                        />{" "}
                        {r.booked_asset_id} · {t("手续费", "Fee")}{" "}
                        <DisplayAmount
                            amount={r.fee_amount ?? "0"}
                            assetId={r.booked_asset_id}
                            locale={ctx.locale}
                        />{" "}
                        {r.booked_asset_id}
                    </div>
                    <small>
                        {t("入账记录", "Posting")} · {r.operation_id}
                    </small>
                </article>
            ))}
            {data?.length === 0 && (
                <p>
                    {t("没有符合筛选条件的已入账支出。", "No posted expenses match these filters.")}
                </p>
            )}
        </>
    );
}
