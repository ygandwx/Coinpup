import { useState } from "react";
import { AccountName } from "./AccountIcon";
import { businessError } from "./business-errors";
import {
    Field,
    LedgerSelect,
    ToolPicker,
    rows,
    stateLabel,
    timestamp,
    translator,
    useRead,
    useTools,
} from "./website-ui";
import type { Binding, Context, Login, Site } from "./website-ui";
import type { WebsiteSave } from "./WebsiteWorkspace";
type Props = {
    ctx: Context;
    sites: Site[];
    logins: Login[];
    save: WebsiteSave;
    busy: boolean;
    revision: number;
};
function DirectoryForm({
    ctx,
    kind,
    site,
    login,
    sites,
    save,
    close,
    busy,
}: {
    ctx: Context;
    kind: "site" | "login";
    site?: Site;
    login?: Login;
    sites: Site[];
    save: WebsiteSave;
    close: () => void;
    busy: boolean;
}) {
    const t = translator(ctx.locale),
        isSite = kind === "site",
        record = site ?? login;
    const [id] = useState(() => record?.id ?? crypto.randomUUID());
    const [name, setName] = useState(site?.name ?? login?.identifier ?? "");
    const [url, setUrl] = useState(site?.url ?? "");
    const [siteId, select] = useState(
        login?.website_id ?? sites.find((s) => !s.archived)?.id ?? "",
    );
    const [note, setNote] = useState(record?.note ?? "");
    const [status, setStatus] = useState<string>(
        site?.archived ? "archived" : (login?.status ?? "active"),
    );
    const path = isSite ? "websites" : "website-accounts",
        title = isSite
            ? record
                ? t("编辑网站", "Edit website")
                : t("新增网站", "New website")
            : record
              ? t("编辑网站账号", "Edit website account")
              : t("新增网站账号", "New website account");
    return (
        <form
            aria-label={title}
            onSubmit={(e) => {
                e.preventDefault();
                const body = {
                    ...(record ? { expected_version: record.version } : { id }),
                    ...(isSite
                        ? { name: name.trim(), url: url.trim(), archived: status === "archived" }
                        : { identifier: name.trim(), website_id: siteId, status }),
                    note: note.trim(),
                };
                void save(record ? path + "/" + id : path, body, record ? "PUT" : "POST", close);
            }}
        >
            <fieldset disabled={busy}>
                <legend>{title}</legend>
                <div className="form-grid">
                    {!isSite && (
                        <Field label={t("所属网站", "Website")}>
                            <select
                                required
                                disabled={!!record}
                                value={siteId}
                                onChange={(e) => select(e.target.value)}
                            >
                                <option value="">—</option>
                                {sites
                                    .filter((s) => !s.archived || s.id === siteId)
                                    .map((s) => (
                                        <option key={s.id} value={s.id}>
                                            {s.name}
                                        </option>
                                    ))}
                            </select>
                        </Field>
                    )}
                    <Field
                        label={
                            isSite
                                ? t("网站名称", "Website name")
                                : t("登录邮箱、用户名或 ID", "Login email, username or ID")
                        }
                    >
                        <input
                            autoComplete="off"
                            required
                            maxLength={isSite ? 160 : 254}
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                        />
                    </Field>
                    {isSite && (
                        <Field label={t("网址", "Website URL")}>
                            <input
                                type="url"
                                placeholder="https://example.invalid"
                                value={url}
                                onChange={(e) => setUrl(e.target.value)}
                            />
                        </Field>
                    )}
                    <Field label={t("状态", "Status")}>
                        <select value={status} onChange={(e) => setStatus(e.target.value)}>
                            {(isSite
                                ? ["active", "archived"]
                                : ["active", "suspended", "archived"]
                            ).map((s) => (
                                <option key={s} value={s}>
                                    {stateLabel(t, s)}
                                </option>
                            ))}
                        </select>
                    </Field>
                    <Field label={t("备注", "Notes")}>
                        <textarea
                            value={note}
                            onChange={(e) => setNote(e.target.value)}
                            maxLength={1000}
                        />
                    </Field>
                </div>
                {!isSite && (
                    <small>
                        {t(
                            "只填写登录标识。密码留在密码管理器。",
                            "Enter the login identifier only. Keep passwords in your password manager.",
                        )}
                    </small>
                )}
                <div className="mini-actions">
                    <button className="primary-button">{t("保存", "Save")}</button>
                    <button type="button" className="secondary-button" onClick={close}>
                        {t("取消", "Cancel")}
                    </button>
                </div>
            </fieldset>
        </form>
    );
}
function Bindings({
    ctx,
    login,
    save,
    busy,
    revision,
}: {
    ctx: Context;
    login: Login;
    save: WebsiteSave;
    busy: boolean;
    revision: number;
}) {
    const t = translator(ctx.locale),
        ledger = ctx.entity.ledger.id,
        cur = login.current_binding;
    const [payer, setPayer] = useState(cur?.payer_ledger_id ?? ledger),
        [tool, setTool] = useState(cur?.payment_tool_id ?? ""),
        [choosing, setChoosing] = useState(false);
    const options = useTools(ctx, payer);
    const records = useRead(
        [ledger, login.id, revision].join(":"),
        (s) => rows<Binding>(ledger, `website-accounts/${login.id}/bindings`, s),
        ctx.onUnauthorized,
    );
    const [history, setHistory] = useState(false);
    const payerLedgers = [
        ...new Set([
            ...(cur ? [cur.payer_ledger_id] : []),
            ...(records.data ?? []).map((x) => x.payer_ledger_id),
        ]),
    ]
        .sort()
        .join(",");
    const names = useRead(
        ledger + ":" + payerLedgers,
        async (signal) => {
            const ledgers = payerLedgers.split(",").filter(Boolean);
            const sources = await Promise.all(
                ledgers.map((id) =>
                    rows<Context["accounts"][number]>(id, "accounts?include_archived=true", signal),
                ),
            );
            return new Map(sources.flat().map((a) => [a.id, a]));
        },
        ctx.onUnauthorized,
    );
    function toolName(id: string) {
        const a = names.data?.get(id);
        return a ? <AccountName account={a} /> : id;
    }
    return (
        <>
            <p>
                {t("当前绑定", "Current binding")} ·{" "}
                {cur ? toolName(cur.payment_tool_id) : t("未绑定", "Unbound")}
                {cur && " · " + timestamp(cur.starts_at, ctx.locale)}
            </p>
            <div className="mini-actions">
                <button
                    type="button"
                    disabled={ctx.entity.archived || busy}
                    onClick={() => {
                        setChoosing(!choosing);
                        setTool(cur?.payment_tool_id ?? "");
                        setPayer(cur?.payer_ledger_id ?? ledger);
                    }}
                >
                    {t("管理绑定", "Manage binding")}
                </button>
                <button type="button" onClick={() => setHistory(!history)} aria-expanded={history}>
                    {t("绑定历史", "Binding history")}
                </button>
            </div>
            {history && (
                <div>
                    {records.error ? (
                        <p role="alert">{businessError(records.error, ctx.locale)}</p>
                    ) : records.data?.length ? (
                        records.data.map((b) => (
                            <p key={b.id}>
                                {toolName(b.payment_tool_id)} · {timestamp(b.starts_at, ctx.locale)}{" "}
                                →{" "}
                                {b.ends_at
                                    ? timestamp(b.ends_at, ctx.locale)
                                    : t("至今", "Present")}
                            </p>
                        ))
                    ) : (
                        t("暂无绑定历史", "No binding history")
                    )}
                </div>
            )}
            {choosing && (
                <form
                    aria-label={t("设置支付工具", "Set payment tool")}
                    onSubmit={(e) => {
                        e.preventDefault();
                        void save(
                            `website-accounts/${login.id}/bindings`,
                            {
                                expected_version: login.version,
                                payer_ledger_id: tool ? payer : null,
                                payment_tool_id: tool || null,
                            },
                            "POST",
                            () => setChoosing(false),
                        );
                    }}
                >
                    <fieldset disabled={busy}>
                        <legend>{t("生效后替代当前绑定", "Replace current binding")}</legend>
                        <div className="form-grid">
                            <LedgerSelect
                                ctx={ctx}
                                value={payer}
                                change={(v) => {
                                    setPayer(v);
                                    setTool("");
                                }}
                                label={t("付款方账本", "Payer ledger")}
                            />
                            <ToolPicker
                                required={false}
                                ctx={ctx}
                                tools={(options.data ?? []).filter((x) => !x.archived)}
                                value={tool}
                                change={setTool}
                                label={t("支付工具", "Payment tool")}
                            />
                        </div>
                        {Boolean(options.error) && (
                            <p role="alert">{businessError(options.error, ctx.locale)}</p>
                        )}
                        <button disabled={cur ? cur.payment_tool_id === tool : !tool}>
                            {tool ? t("确认绑定", "Confirm binding") : t("结束绑定", "End binding")}
                        </button>
                    </fieldset>
                </form>
            )}
        </>
    );
}
export function WebsiteDirectory({ ctx, sites, logins, save, busy, revision }: Props) {
    const t = translator(ctx.locale);
    const [search, setSearch] = useState(""),
        [edit, setEdit] = useState<{ kind: "site" | "login"; site?: Site; login?: Login } | null>(
            null,
        ),
        [del, setDel] = useState<{ path: string; id: string; version: number } | null>(null),
        [selected, setSelected] = useState("");
    const match = (...v: (string | null | undefined)[]) =>
        v.join(" ").toLowerCase().includes(search.trim().toLowerCase());
    return (
        <>
            <div className="section-heading">
                <h2>{t("网站与账号", "Websites and accounts")}</h2>
                <div className="mini-actions">
                    <button
                        disabled={busy || ctx.entity.archived}
                        onClick={() => setEdit({ kind: "site" })}
                    >
                        {t("新增网站", "New website")}
                    </button>
                    <button
                        disabled={busy || ctx.entity.archived || !sites.some((s) => !s.archived)}
                        onClick={() => setEdit({ kind: "login" })}
                    >
                        {t("新增网站账号", "New website account")}
                    </button>
                </div>
            </div>
            {edit && (
                <DirectoryForm
                    key={edit.site?.id ?? edit.login?.id ?? edit.kind}
                    ctx={ctx}
                    sites={sites}
                    {...edit}
                    save={save}
                    busy={busy}
                    close={() => setEdit(null)}
                />
            )}
            <Field label={t("搜索网站或账号", "Search websites or accounts")}>
                <input
                    type="search"
                    autoComplete="off"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                />
            </Field>
            {sites
                .filter(
                    (s) =>
                        match(s.name, s.url, s.note) ||
                        logins.some((l) => l.website_id === s.id && match(l.identifier, l.note)),
                )
                .map((s) => (
                    <article key={s.id} className="site-record">
                        <h3>
                            {s.name} {s.archived && <small>{t("已归档", "Archived")}</small>}
                        </h3>
                        <span>{s.url}</span>
                        {s.note && <p>{s.note}</p>}
                        <div className="mini-actions">
                            <button
                                disabled={busy || ctx.entity.archived}
                                onClick={() => setEdit({ kind: "site", site: s })}
                            >
                                {t("编辑网站", "Edit website")}
                            </button>
                            <button
                                disabled={busy || ctx.entity.archived}
                                onClick={() => setDel({ path: "websites", ...s })}
                            >
                                {t("删除网站", "Delete website")}
                            </button>
                        </div>
                        {logins
                            .filter(
                                (l) =>
                                    l.website_id === s.id &&
                                    (match(s.name, s.url, s.note) || match(l.identifier, l.note)),
                            )
                            .map((l) => (
                                <fieldset key={l.id}>
                                    <legend>
                                        {l.identifier} · {stateLabel(t, l.status ?? "active")}
                                    </legend>
                                    {l.note && <p>{l.note}</p>}
                                    <div className="mini-actions">
                                        <button
                                            aria-expanded={selected === l.id}
                                            onClick={() =>
                                                setSelected(selected === l.id ? "" : l.id)
                                            }
                                        >
                                            {t("支付绑定", "Payment bindings")}
                                        </button>
                                        <button
                                            disabled={busy || ctx.entity.archived}
                                            onClick={() => setEdit({ kind: "login", login: l })}
                                        >
                                            {t("编辑账号", "Edit account login")}
                                        </button>
                                        <button
                                            disabled={busy || ctx.entity.archived}
                                            onClick={() =>
                                                setDel({ path: "website-accounts", ...l })
                                            }
                                        >
                                            {t("删除账号", "Delete login")}
                                        </button>
                                    </div>
                                    {selected === l.id && (
                                        <Bindings
                                            ctx={ctx}
                                            login={l}
                                            save={save}
                                            busy={busy}
                                            revision={revision}
                                        />
                                    )}
                                </fieldset>
                            ))}
                    </article>
                ))}
            {!sites.length && (
                <p>
                    {t(
                        "先添加一个网站，再登记此账本使用的账号。",
                        "Add a website, then register the login used by this ledger.",
                    )}
                </p>
            )}
            {del && (
                <fieldset>
                    <legend>{t("确认删除", "Confirm deletion")}</legend>
                    <p>
                        {t(
                            "有历史引用的资料只能归档。",
                            "Records referenced by history can be archived.",
                        )}
                    </p>
                    <div className="mini-actions">
                        <button
                            disabled={busy}
                            onClick={() =>
                                void save(
                                    `${del.path}/${del.id}?expected_version=${del.version}`,
                                    undefined,
                                    "DELETE",
                                    () => setDel(null),
                                )
                            }
                        >
                            {t("确认删除记录", "Delete record")}
                        </button>
                        <button onClick={() => setDel(null)}>{t("保留", "Keep record")}</button>
                    </div>
                </fieldset>
            )}
        </>
    );
}
