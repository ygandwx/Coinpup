import { WebsiteWorkspace, WebsiteAgenda } from "./WebsiteWorkspace";
import type { Tab as WebsiteTab } from "./website-ui";
import type { PendingWebsiteRecord } from "./pending-website-record";
import type { PendingWebsiteExpense } from "./pending-website-expense";
import { Dashboard } from "./Dashboard";
import { LoadingSkeleton } from "./LoadingSkeleton";
import { InvoiceProfilePanel } from "./InvoiceProfilePanel";
import type { PendingInvoiceProfiles } from "./pending-invoice-profiles";
import { InvoiceIssuePanel } from "./InvoiceIssuePanel";
import type { PendingInvoiceController } from "./pending-invoice";
import { InvoiceHistoryPanel } from "./InvoiceHistoryPanel";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { FormEvent, ReactNode } from "react";
import { ApiError, checkHealth } from "./api";
import type { Session } from "./api";
import { PasswordSettings } from "./PasswordSettings";
import type { Locale } from "./i18n";
import { EntityMark } from "./EntityMark";
import { EntityForm } from "./EntityForm";
import { AccountDrawer } from "./AccountDrawer";
import { AccountForm } from "./AccountForm";
import { CardDetailsDrawer } from "./CardDetailsDrawer";
import { AccountBalanceChart, AccountCard } from "./AccountCard";
import { AccountIdentityIcon } from "./AccountIcon";
import { AssetIcon } from "./AssetIcon";
import { maskCardNumber } from "./account-details";
import { formatAssetAmount } from "./money";
import { prepareAccountBalances } from "./account-charts";
import { businessError } from "./business-errors";
import { TransactionsPanel } from "./TransactionsPanel";
import { AssetsPanel } from "./AssetsPanel";
import { PeriodPanel } from "./PeriodPanel";
import type { PendingPeriodController } from "./pending-period";
import type { PendingMasterDataController } from "./pending-business";
import { MasterPanel } from "./MasterPanel";
import { BusinessDraftPanel } from "./BusinessDraftPanel";
import { RecurringPanel } from "./RecurringPanel";
import { BusinessConfirmationPanel } from "./BusinessConfirmationPanel";
import { BusinessCreditPanel } from "./BusinessCreditPanel";
import type { PendingBusinessCreditController } from "./pending-business-credit";
import { BusinessSettlementPanel } from "./BusinessSettlementPanel";
import type { PendingBusinessSettlementController } from "./pending-business-settlement";
import type { PendingBusinessConfirmationController } from "./pending-business-confirmation";
import { ReminderPanel } from "./ReminderPanel";
import type { PendingReminderController } from "./pending-reminder";
import type { PendingReminderEmail } from "./pending-reminder-email";
import type { PendingRecurringController } from "./pending-recurring";
import type { PendingBusinessDraftController } from "./pending-business-drafts";
import { ControlBalancesPanel } from "./ControlBalancesPanel";
import { InterledgerPanel } from "./InterledgerPanel";
import { PlatformTransfersPanel } from "./PlatformTransfersPanel";
import { ValuationWorkspace } from "./ValuationWorkspace";
import type { PendingPrice } from "./pending-price";
import type { PendingInterledger } from "./pending-interledger";
import type { PendingPlatformTransfer } from "./pending-platform-transfer";
import { FilesPanel } from "./FilesPanel";
import { ConfirmationStatus } from "./ConfirmationStatus";
import { OcrCopyStatus } from "./OcrCopyStatus";
import type { OcrCopyController } from "./ocr-copy";
import type { PendingConfirmationController } from "./pending-confirmations";
import { OcrPanel } from "./OcrPanel";
import type { OcrJobIntents } from "./ocr-job-intents";
import type { PendingUploadController } from "./pending-upload";
import type { PendingCommandController } from "./pending-command";
import { COMPANY_CONTACT_FIELDS, REGIONS } from "./regions";
import type { CountryCode } from "./regions";
import {
    createAccount,
    createCategory,
    createEntity,
    getEntity,
    listAccounts,
    listAssets,
    listBalances,
    listCategories,
    listEntities,
    revealCardNumber,
    updateAccount,
    updateCategory,
    updateEntity,
} from "./ledger-api";
import type {
    Account,
    Asset,
    Balance,
    Category,
    Entity,
    EntityCreateBody,
    EntityUpdateBody,
    AccountCreateBody,
    AccountUpdateBody,
    CategoryCreateBody,
    CategoryUpdateBody,
} from "./ledger-api";
import { WorkspaceNavigation, isWorkspaceView } from "./WorkspaceNavigation";
import type { WorkspaceView as View } from "./WorkspaceNavigation";
import "./workspace.css";

type Editor =
    | { kind: "entity"; value?: Entity }
    | { kind: "account"; value?: Account }
    | { kind: "category"; value?: Category };
type LedgerData = { id: string; accounts: Account[]; categories: Category[]; balances: Balance[] };
const text = (locale: Locale, zh: string, en: string) => (locale === "zh" ? zh : en);

function initialView(): View {
    const requested = new URLSearchParams(window.location.search).get("view");
    if (requested === "documents") return "files";
    return requested !== "files" && isWorkspaceView(requested) ? requested : "overview";
}

async function everyPage<T>(read: (offset: number) => Promise<T[]>): Promise<T[]> {
    const result: T[] = [];
    for (let offset = 0; offset <= 100000; offset += 100) {
        const items = await read(offset);
        result.push(...items);
        if (items.length < 100) return result;
    }
    throw new ApiError("server");
}

function CategoryForm({
    locale,
    category,
    categories,
    busy,
    error,
    onSubmit,
    onCancel,
}: {
    locale: Locale;
    category?: Category;
    categories: Category[];
    busy: boolean;
    error: string | null;
    onSubmit: (body: CategoryCreateBody | CategoryUpdateBody) => void;
    onCancel: () => void;
}) {
    const t = (zh: string, en: string) => text(locale, zh, en);
    const [id] = useState(() => crypto.randomUUID());
    const [name, setName] = useState(category?.name ?? "");
    const [english, setEnglish] = useState(category?.name_en ?? "");
    const [kind, setKind] = useState<"expense" | "income">(
        (category?.kind as "expense" | "income") ?? "expense",
    );
    const [parent, setParent] = useState(category?.parent_id ?? "");
    function submit(event: FormEvent) {
        event.preventDefault();
        if (busy) return;
        const names = { name: name.trim(), name_en: english.trim() || null };
        onSubmit(
            category
                ? { ...names, expected_version: category.version }
                : { ...names, id, kind, parent_id: parent || null },
        );
    }
    return (
        <form onSubmit={submit} aria-busy={busy}>
            <div className="form-grid">
                <div className="field">
                    <label htmlFor="category-name">{t("分类名称", "Category name")}</label>
                    <input
                        id="category-name"
                        required
                        maxLength={160}
                        value={name}
                        disabled={busy}
                        onChange={(event) => setName(event.target.value)}
                    />
                </div>
                <div className="field">
                    <label htmlFor="category-english">{t("英文名称", "English name")}</label>
                    <input
                        id="category-english"
                        maxLength={160}
                        value={english}
                        disabled={busy}
                        onChange={(event) => setEnglish(event.target.value)}
                    />
                </div>
                <div className="field">
                    <label htmlFor="category-kind">{t("类型", "Type")}</label>
                    <select
                        id="category-kind"
                        value={kind}
                        disabled={busy || !!category}
                        onChange={(event) => {
                            setKind(event.target.value as "expense" | "income");
                            setParent("");
                        }}
                    >
                        <option value="expense">{t("支出", "Expense")}</option>
                        <option value="income">{t("收入", "Income")}</option>
                    </select>
                </div>
                <div className="field">
                    <label htmlFor="category-parent">{t("上级分类", "Parent category")}</label>
                    <select
                        id="category-parent"
                        value={parent}
                        disabled={busy || !!category}
                        onChange={(event) => setParent(event.target.value)}
                    >
                        <option value="">{t("无（顶级分类）", "None (top level)")}</option>
                        {categories
                            .filter(
                                (item) =>
                                    item.kind === kind && (!item.archived || item.id === parent),
                            )
                            .map((item) => (
                                <option key={item.id} value={item.id}>
                                    {locale === "en" ? item.name_en || item.name : item.name}
                                </option>
                            ))}
                    </select>
                </div>
            </div>
            {category && (
                <p className="help-text">
                    {t(
                        "编辑时保留分类类型和层级，历史记录会继续引用此分类。",
                        "The category type and parent stay fixed, preserving historical references.",
                    )}
                </p>
            )}
            {error && (
                <p className="inline-error" role="alert">
                    {error}
                </p>
            )}
            <div className="form-actions">
                <button
                    className="secondary-button"
                    type="button"
                    onClick={onCancel}
                    disabled={busy}
                >
                    {t("取消", "Cancel")}
                </button>
                <button className="primary-button" disabled={busy}>
                    {busy ? t("保存中…", "Saving…") : t("保存", "Save")}
                </button>
            </div>
        </form>
    );
}

function SettingsPanel({ locale }: { locale: Locale }) {
    const t = (zh: string, en: string) => text(locale, zh, en);
    const [results, setResults] = useState<{ live: boolean; ready: boolean } | null>(null);
    const [loading, setLoading] = useState(true);
    const [refresh, setRefresh] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        setLoading(true);
        void Promise.allSettled([
            checkHealth("live", controller.signal),
            checkHealth("ready", controller.signal),
        ]).then(([live, ready]) => {
            if (controller.signal.aborted) return;
            setResults({
                live: live.status === "fulfilled" && live.value,
                ready: ready.status === "fulfilled" && ready.value,
            });
            setLoading(false);
        });
        return () => controller.abort();
    }, [refresh]);
    return (
        <section className="business-panel">
            <div className="section-heading">
                <h2>{t("服务状态", "Service status")}</h2>
                <button
                    className="secondary-button"
                    disabled={loading}
                    onClick={() => setRefresh((value) => value + 1)}
                >
                    {t("刷新状态", "Refresh status")}
                </button>
            </div>
            <div className="health-cards">
                {(["live", "ready"] as const).map((kind) => (
                    <article className="health-card" key={kind}>
                        <h3>
                            {kind === "live"
                                ? t("应用服务", "Application service")
                                : t("数据库连接", "Database connection")}
                        </h3>
                        <span
                            data-testid={`${kind}-status`}
                            role="status"
                            className={`status-pill ${results?.[kind] ? "good" : "neutral"}`}
                        >
                            {loading
                                ? t("检查中", "Checking")
                                : results?.[kind]
                                  ? t("连接正常", "Available")
                                  : t("暂不可用", "Unavailable")}
                        </span>
                    </article>
                ))}
            </div>
            <p className="help-text">
                {t(
                    "这些检查显示当前连接状态。备份与恢复在服务器上执行。",
                    "These checks show connectivity. Backups and restores are managed on your server.",
                )}
            </p>
        </section>
    );
}

export function BusinessWorkspace({
    session,
    locale,
    accountEditorLanguageControl,
    commands,
    uploads,
    ocrJobs,
    confirmations,
    copies,
    periods,
    masters,
    drafts,
    recurring,
    reminders,
    reminderEmail,
    businessConfirmations,
    settlements,
    credits,
    invoices,
    invoiceProfiles,
    interledger,
    platformTransfers,
    websiteExpenses,
    websiteRecords,
    prices,
    onUnauthorized,
    onSessionChanged,
}: {
    session: Session;
    locale: Locale;
    accountEditorLanguageControl?: ReactNode;
    commands: PendingCommandController;
    uploads: PendingUploadController;
    ocrJobs: OcrJobIntents;
    confirmations: PendingConfirmationController;
    copies: OcrCopyController;
    periods: PendingPeriodController;
    masters: PendingMasterDataController;
    drafts: PendingBusinessDraftController;
    recurring: PendingRecurringController;
    reminders: PendingReminderController;
    reminderEmail: PendingReminderEmail;
    businessConfirmations: PendingBusinessConfirmationController;
    settlements: PendingBusinessSettlementController;
    credits: PendingBusinessCreditController;
    invoices: PendingInvoiceController;
    invoiceProfiles: PendingInvoiceProfiles;
    interledger: PendingInterledger;
    platformTransfers: PendingPlatformTransfer;
    websiteExpenses: PendingWebsiteExpense;
    websiteRecords: PendingWebsiteRecord;
    prices: PendingPrice;
    onUnauthorized: () => void;
    onSessionChanged: (previous: Session, replacement: Session) => void;
}) {
    const t = (zh: string, en: string) => text(locale, zh, en);
    const pending = useSyncExternalStore(commands.subscribe, commands.getSnapshot);
    const confirmation = useSyncExternalStore(confirmations.subscribe, confirmations.getSnapshot);
    const confirmationLocked = !["idle", "rejected", "confirmed"].includes(confirmation.status);
    const upload = useSyncExternalStore(uploads.subscribe, uploads.getSnapshot);
    const copy = useSyncExternalStore(copies.subscribe, copies.getSnapshot);
    const copyLocked = copy.context !== null;
    const period = useSyncExternalStore(periods.subscribe, periods.getSnapshot);
    const periodLocked = !["idle", "rejected", "confirmed"].includes(period.status);
    const periodRecoveryLedger = periodLocked ? period.plan?.ledgerId : undefined;
    const draft = useSyncExternalStore(drafts.subscribe, drafts.getSnapshot);
    const draftLocked = !["idle", "rejected", "confirmed", "conflict"].includes(draft.status);
    const draftRecoveryLedger = draftLocked ? draft.plan?.ledgerId : undefined;
    const [draftEditing, setDraftEditing] = useState(false);
    const recurringState = useSyncExternalStore(recurring.subscribe, recurring.getSnapshot);
    const recurringLocked = !["idle", "rejected", "confirmed", "conflict"].includes(
        recurringState.status,
    );
    const recurringRecoveryLedger = recurringLocked ? recurringState.plan?.ledgerId : undefined;
    const [recurringEditing, setRecurringEditing] = useState(false);
    const businessConfirmation = useSyncExternalStore(
        businessConfirmations.subscribe,
        businessConfirmations.getSnapshot,
    );
    const businessConfirmationLocked = !["idle", "confirmed", "rejected"].includes(
        businessConfirmation.status,
    );
    const businessRecoveryLedger = businessConfirmationLocked
        ? businessConfirmation.plan?.ledgerId
        : undefined;
    const [businessConfirmationEditing, setBusinessConfirmationEditing] = useState(false);
    const credit = useSyncExternalStore(credits.subscribe, credits.getSnapshot);
    const creditLocked = !["idle", "confirmed", "rejected"].includes(credit.status);
    const creditRecoveryLedger = creditLocked ? credit.plan?.ledgerId : undefined;
    const invoice = useSyncExternalStore(invoices.subscribe, invoices.getSnapshot);
    const profile = useSyncExternalStore(invoiceProfiles.subscribe, invoiceProfiles.getSnapshot);
    const interledgerState = useSyncExternalStore(interledger.subscribe, interledger.getSnapshot);
    const interledgerLocked = !["idle", "rejected", "confirmed"].includes(interledgerState.status);
    const websiteState = useSyncExternalStore(
        websiteExpenses.subscribe,
        websiteExpenses.getSnapshot,
    );
    const websiteMaster = useSyncExternalStore(
        websiteRecords.subscribe,
        websiteRecords.getSnapshot,
    );
    const unresolvedWebsite = (status: string) =>
        !["idle", "rejected", "confirmed", "conflict"].includes(status);
    const websiteLocked =
        unresolvedWebsite(websiteState.status) || unresolvedWebsite(websiteMaster.status);
    const recoveryTab = unresolvedWebsite(websiteState.status) ? "spend" : websiteMaster.plan?.tab;
    const websiteRecovery = websiteLocked
        ? unresolvedWebsite(websiteState.status)
            ? websiteState.plan?.ledgerId
            : websiteMaster.plan?.ledgerId
        : undefined;
    const [websiteTab, setWebsiteTab] = useState<WebsiteTab>("directory");
    const platformTransferState = useSyncExternalStore(
        platformTransfers.subscribe,
        platformTransfers.getSnapshot,
    );
    const platformTransferLocked = !["idle", "rejected", "confirmed", "conflict"].includes(
        platformTransferState.status,
    );
    const platformRecoveryLedger = platformTransferLocked
        ? platformTransferState.plan?.ledgerId
        : undefined;
    const priceState = useSyncExternalStore(prices.subscribe, prices.getSnapshot);
    const priceLocked = !["idle", "rejected", "confirmed", "conflict"].includes(priceState.status);
    const profileLocked = !["idle", "confirmed", "rejected", "conflict"].includes(profile.status);
    const profileRecoveryLedger = profileLocked ? profile.plan?.ledgerId : undefined;
    const invoiceLocked = !["idle", "confirmed", "rejected"].includes(invoice.status);
    const invoiceRecoveryLedger = invoiceLocked ? invoice.plan?.ledgerId : undefined;
    const [invoiceEditing, setInvoiceEditing] = useState(false);
    const [invoiceMode, setInvoiceMode] = useState<"history" | "issue" | "profile">("history");
    const [creditEditing, setCreditEditing] = useState(false);
    const [settlementEditing, setSettlementEditing] = useState(false);
    const settlement = useSyncExternalStore(settlements.subscribe, settlements.getSnapshot);
    const settlementLocked = !["idle", "confirmed", "rejected"].includes(settlement.status);
    const settlementRecoveryLedger = settlementLocked ? settlement.plan?.ledgerId : undefined;
    const reminderState = useSyncExternalStore(reminders.subscribe, reminders.getSnapshot);
    const mailState = useSyncExternalStore(reminderEmail.subscribe, reminderEmail.getSnapshot);
    const unresolvedReminder = (status: string) =>
        !["idle", "rejected", "confirmed", "conflict"].includes(status);
    const reminderLocked =
        unresolvedReminder(reminderState.status) || unresolvedReminder(mailState.status);
    const reminderRecoveryLedger = unresolvedReminder(reminderState.status)
        ? reminderState.plan?.ledgerId
        : unresolvedReminder(mailState.status)
          ? mailState.plan?.ledgerId
          : undefined;
    const [reminderEditing, setReminderEditing] = useState(false);
    const [draftTarget, setDraftTarget] = useState<{ entityId: string; id: string } | null>(() => {
        const params = new URLSearchParams(window.location.search);
        const id = params.get("draft"),
            entityId = params.get("entity");
        return id &&
            entityId &&
            /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)
            ? { entityId, id }
            : null;
    });
    const master = useSyncExternalStore(masters.subscribe, masters.getSnapshot);
    const masterLocked = !["idle", "rejected", "confirmed", "conflict"].includes(master.status);
    const masterRecoveryLedger = masterLocked ? master.plan?.ledgerId : undefined;
    const [masterEditing, setMasterEditing] = useState(false);
    const [ocrEditing, setOcrEditing] = useState(false);
    const [fileEditing, setFileEditing] = useState(false);
    const [fileOperation, setFileOperation] = useState<string | null>(() => {
        const value = new URLSearchParams(window.location.search).get("operation");
        return value &&
            /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)
            ? value
            : null;
    });
    const uploadLocked = !["idle", "rejected", "confirmed"].includes(upload.status);
    const [financialEditing, setFinancialEditing] = useState(false);
    const financialLocked = !["idle", "rejected", "confirmed"].includes(pending.status);
    const navigationLocked =
        financialEditing ||
        financialLocked ||
        fileEditing ||
        uploadLocked ||
        ocrEditing ||
        confirmationLocked ||
        copyLocked ||
        periodLocked ||
        masterLocked ||
        masterEditing ||
        draftLocked ||
        draftEditing ||
        recurringLocked ||
        recurringEditing ||
        reminderLocked ||
        reminderEditing ||
        businessConfirmationLocked ||
        businessConfirmationEditing ||
        settlementEditing ||
        settlementLocked ||
        creditLocked ||
        creditEditing ||
        invoiceLocked ||
        invoiceEditing ||
        profileLocked ||
        interledgerLocked ||
        websiteLocked ||
        platformTransferLocked ||
        priceLocked;
    const [view, setView] = useState<View>(initialView);
    const [selectedId, setSelectedId] = useState(
        () => new URLSearchParams(window.location.search).get("entity") ?? "",
    );
    const [entities, setEntities] = useState<Entity[]>([]);
    const [assets, setAssets] = useState<Asset[]>([]);
    const [data, setData] = useState<LedgerData | null>(null);
    const [loading, setLoading] = useState(true);
    const [ledgerLoading, setLedgerLoading] = useState(false);
    const [loadError, setLoadError] = useState<unknown>(null);
    const [actionError, setActionError] = useState<unknown>(null);
    const [editor, setEditor] = useState<Editor | null>(null);
    const [cardDetails, setCardDetails] = useState<Account | null>(null);
    const [busy, setBusy] = useState(false);
    const [showArchived, setShowArchived] = useState(false);
    const [refresh, setRefresh] = useState(0);
    const [notice, setNotice] = useState(false);
    const [savedAccount, setSavedAccount] = useState<Pick<Account, "id" | "version"> | null>(null);
    const refreshGeneration = useRef(0);
    const editorTrigger = useRef<HTMLElement | null>(null);
    const onUnauthorizedRef = useRef(onUnauthorized);
    onUnauthorizedRef.current = onUnauthorized;
    const entity = entities.find((item) => item.id === selectedId);
    const ledgerId = entity?.ledger.id;
    const current = data?.id === ledgerId ? data : null;
    const visibleEntities = entities.filter(
        (item) => showArchived || !item.archived || item.id === selectedId,
    );
    const errorText = actionError ? businessError(actionError, locale) : null;
    const labels: Record<View, string> = {
        files: t("票据与证件", "Documents"),
        ocr: t("识别与复核", "Recognition and review"),
        transactions: t("流水", "Transactions"),
        assets: t("资产", "Assets"),
        overview: t("总览", "Overview"),
        accounts: t("账户", "Accounts"),
        controls: t("往来余额", "Control balances"),
        interledger: t("代付与偿还", "Advances and repayments"),
        websites: t("网站与订阅", "Websites & subscriptions"),
        "platform-transfers": t("平台充提", "Platform transfers"),
        valuation: t("汇总与估值", "Consolidated reports"),
        periods: t("结账与重开", "Period closing"),
        masters: t("往来与项目", "Parties and projects"),
        drafts: t("经营草稿", "Business drafts"),
        recurring: t("周期Invoice", "Recurring invoices"),
        "business-confirmations": t("单据确认", "Confirm documents"),
        "business-settlements": t("经营收付", "Business settlements"),
        "business-credits": t("贷项", "Credits"),
        invoices: t("商业发票", "Commercial invoices"),
        reminders: t("提醒事项", "Reminder events"),
        categories: t("分类", "Categories"),
        details: t("账本资料", "Ledger details"),
        settings: t("设置", "Settings"),
    };

    useEffect(() => {
        if (!pending.command || !entities.length) return;
        const owner = entities.find((item) => item.ledger.id === pending.command?.ledgerId);
        if (owner) {
            setSelectedId(owner.id);
            setView("transactions");
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps -- Navigate only when the frozen command key or entity list changes; retries retain its ledger.
    }, [pending.command?.key, entities]);
    useEffect(() => {
        if (
            !financialLocked &&
            !uploadLocked &&
            !confirmationLocked &&
            !copyLocked &&
            !periodLocked &&
            !masterLocked &&
            !draftLocked &&
            !recurringLocked &&
            !reminderLocked &&
            !businessConfirmationLocked &&
            !settlementLocked &&
            !creditLocked &&
            !invoiceLocked &&
            !profileLocked &&
            !interledgerLocked &&
            !websiteLocked &&
            !platformTransferLocked &&
            !priceLocked
        )
            return;
        const warn = (event: BeforeUnloadEvent) => {
            event.preventDefault();
            event.returnValue = "";
        };
        window.addEventListener("beforeunload", warn);
        return () => window.removeEventListener("beforeunload", warn);
    }, [
        financialLocked,
        uploadLocked,
        confirmationLocked,
        copyLocked,
        periodLocked,
        masterLocked,
        draftLocked,
        recurringLocked,
        reminderLocked,
        businessConfirmationLocked,
        settlementLocked,
        creditLocked,
        invoiceLocked,
        profileLocked,
        interledgerLocked,
        websiteLocked,
        platformTransferLocked,
        priceLocked,
    ]);
    useEffect(() => {
        if (interledgerLocked) setView("interledger");
        if (priceLocked) setView("valuation");
    }, [interledgerLocked, priceLocked]);
    useEffect(() => {
        if (!websiteRecovery) return;
        const target = entities.find((e) => e.ledger.id === websiteRecovery);
        if (target) {
            setSelectedId(target.id);
            setWebsiteTab(recoveryTab ?? "directory");
            setView("websites");
        }
    }, [entities, websiteRecovery, recoveryTab]);
    useEffect(() => {
        if (!platformRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === platformRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("platform-transfers");
        }
    }, [entities, platformRecoveryLedger]);
    useEffect(() => {
        if (!upload.command || !entities.length) return;
        const owner = entities.find((item) => item.ledger.id === upload.command?.ledgerId);
        if (owner) {
            setSelectedId(owner.id);
            setFileOperation(upload.command.operationId);
            setView("files");
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps -- Navigate only when the frozen upload ID or entity list changes; retries retain its ledger and operation.
    }, [upload.command?.uploadId, entities]);

    useEffect(() => {
        if (!recurringRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === recurringRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("recurring");
        }
    }, [recurringRecoveryLedger, entities]);
    useEffect(() => {
        if (!reminderRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === reminderRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("reminders");
        }
    }, [reminderRecoveryLedger, entities]);
    useEffect(() => {
        if (!draftRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === draftRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("drafts");
        }
    }, [draftRecoveryLedger, entities]);
    useEffect(() => {
        if (!masterRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === masterRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("masters");
        }
    }, [masterRecoveryLedger, entities]);
    useEffect(() => {
        if (!periodRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === periodRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("periods");
        }
    }, [periodRecoveryLedger, entities]);

    useEffect(() => {
        if (!businessRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === businessRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("business-confirmations");
        }
    }, [businessRecoveryLedger, entities]);
    useEffect(() => {
        if (!settlementRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === settlementRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("business-settlements");
        }
    }, [settlementRecoveryLedger, entities]);
    useEffect(() => {
        if (!profileRecoveryLedger) return;
        const owner = entities.find((e) => e.ledger.id === profileRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("invoices");
            setInvoiceMode("profile");
        }
    }, [profileRecoveryLedger, entities]);
    useEffect(() => {
        if (!invoiceRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === invoiceRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("invoices");
            setInvoiceMode("issue");
        }
    }, [invoiceRecoveryLedger, entities]);
    useEffect(() => {
        if (!creditRecoveryLedger) return;
        const owner = entities.find((item) => item.ledger.id === creditRecoveryLedger);
        if (owner) {
            setSelectedId(owner.id);
            setView("business-credits");
        }
    }, [creditRecoveryLedger, entities]);

    function failure(error: unknown) {
        if (error instanceof ApiError && error.kind === "unauthorized") onUnauthorizedRef.current();
        else setActionError(error);
    }
    useEffect(() => {
        const controller = new AbortController();
        setLoading(true);
        setLoadError(null);
        void Promise.all([
            everyPage((offset) =>
                listEntities({ include_archived: true, limit: 100, offset }, controller.signal),
            ),
            everyPage((offset) =>
                listAssets({ include_disabled: true, limit: 100, offset }, controller.signal),
            ),
        ])
            .then(([loadedEntities, loadedAssets]) => {
                if (controller.signal.aborted) return;
                setEntities(loadedEntities);
                setAssets(loadedAssets);
                setSelectedId((previous) =>
                    loadedEntities.some((item) => item.id === previous)
                        ? previous
                        : ((loadedEntities.find((item) => !item.archived) ?? loadedEntities[0])
                              ?.id ?? ""),
                );
                setLoading(false);
            })
            .catch((error) => {
                if (controller.signal.aborted) return;
                setLoading(false);
                if (error instanceof ApiError && error.kind === "unauthorized")
                    onUnauthorizedRef.current();
                else setLoadError(error);
            });
        return () => controller.abort();
    }, [session.user.id, refresh]);

    useEffect(() => {
        if (!ledgerId) {
            setData(null);
            return;
        }
        const controller = new AbortController();
        setLedgerLoading(true);
        setLoadError(null);
        void Promise.all([
            everyPage((offset) =>
                listAccounts(
                    ledgerId,
                    { include_archived: true, limit: 100, offset },
                    controller.signal,
                ),
            ),
            everyPage((offset) =>
                listCategories(
                    ledgerId,
                    { include_archived: true, limit: 100, offset },
                    controller.signal,
                ),
            ),
            everyPage((offset) =>
                listBalances(ledgerId, { limit: 100, offset }, controller.signal),
            ),
        ])
            .then(([accounts, categories, balances]) => {
                if (controller.signal.aborted) return;
                setData({ id: ledgerId, accounts, categories, balances });
                setLedgerLoading(false);
            })
            .catch((error) => {
                if (controller.signal.aborted) return;
                setData(null);
                setLedgerLoading(false);
                if (error instanceof ApiError && error.kind === "unauthorized")
                    onUnauthorizedRef.current();
                else setLoadError(error);
            });
        return () => controller.abort();
    }, [ledgerId, refresh, session.user.id]);

    useEffect(() => {
        const params = new URLSearchParams();
        // Keep the established public URL while using the files name internally.
        params.set("view", view === "files" ? "documents" : view);
        if (view === "files" && fileOperation) params.set("operation", fileOperation);
        if (selectedId) params.set("entity", selectedId);
        if (view === "drafts" && draftTarget?.entityId === selectedId)
            params.set("draft", draftTarget.id);
        window.history.replaceState(null, "", `/?${params.toString()}`);
        document.title = `${labels[view]} · Coinpup`;
        // eslint-disable-next-line react-hooks/exhaustive-deps -- Labels are derived solely from locale; view and locale already trigger the title update.
    }, [view, selectedId, locale, fileOperation, draftTarget]);

    function openEditor(next: Editor) {
        editorTrigger.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setActionError(null);
        setNotice(false);
        setSavedAccount(null);
        setEditor(next);
    }
    function restoreEditorFocus() {
        const trigger = editorTrigger.current;
        requestAnimationFrame(() => {
            if (trigger?.isConnected) trigger.focus();
            else document.getElementById("business-title")?.focus();
        });
    }
    function closeEditor() {
        setEditor(null);
        setActionError(null);
        restoreEditorFocus();
    }
    function viewCardDetails(account: Account) {
        editorTrigger.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setCardDetails(account);
    }
    function closeCardDetails() {
        setCardDetails(null);
        restoreEditorFocus();
    }
    function reload() {
        setLoadError(null);
        setActionError(null);
        setRefresh((value) => value + 1);
    }
    async function save(
        body:
            | EntityCreateBody
            | EntityUpdateBody
            | AccountCreateBody
            | AccountUpdateBody
            | CategoryCreateBody
            | CategoryUpdateBody,
    ) {
        if (!editor || busy) return;
        setBusy(true);
        setActionError(null);
        setNotice(false);
        const generation = ++refreshGeneration.current;
        let savedAccount: Account | null = null;
        try {
            const csrf = session.csrf_token;
            if (editor.kind === "entity") {
                const saved = editor.value
                    ? await updateEntity(csrf, editor.value.id, body as EntityUpdateBody)
                    : await createEntity(csrf, body as EntityCreateBody);
                setEntities((previous) => [
                    ...previous.filter((item) => item.id !== saved.id),
                    saved,
                ]);
                setSelectedId(saved.id);
            } else if (ledgerId && editor.kind === "account") {
                savedAccount = editor.value
                    ? await updateAccount(
                          csrf,
                          ledgerId,
                          editor.value.id,
                          body as AccountUpdateBody,
                      )
                    : await createAccount(csrf, ledgerId, body as AccountCreateBody);
            } else if (ledgerId && editor.kind === "category") {
                if (editor.value)
                    await updateCategory(
                        csrf,
                        ledgerId,
                        editor.value.id,
                        body as CategoryUpdateBody,
                    );
                else await createCategory(csrf, ledgerId, body as CategoryCreateBody);
            } else throw new ApiError("server");
            if (generation !== refreshGeneration.current) return;
            if (savedAccount) {
                setSavedAccount({ id: savedAccount.id, version: savedAccount.version });
                setView("accounts");
                closeEditor();
            } else setEditor(null);
            setNotice(true);
            setRefresh((value) => value + 1);
        } catch (error) {
            failure(error);
        } finally {
            setBusy(false);
        }
    }

    async function reloadEditor() {
        if (!editor?.value || busy) return;
        setBusy(true);
        setActionError(null);
        try {
            if (editor.kind === "entity") {
                const value = await getEntity(editor.value.id);
                setEditor({ kind: "entity", value });
                setEntities((previous) =>
                    previous.map((item) => (item.id === value.id ? value : item)),
                );
            } else if (ledgerId && editor.kind === "account") {
                const accounts = await everyPage((offset) =>
                    listAccounts(ledgerId, { include_archived: true, offset, limit: 100 }),
                );
                const value = accounts.find((item) => item.id === editor.value?.id);
                if (!value) throw new ApiError("server");
                setEditor({ kind: "account", value });
            } else if (ledgerId && editor.kind === "category") {
                const categories = await everyPage((offset) =>
                    listCategories(ledgerId, { include_archived: true, offset, limit: 100 }),
                );
                const value = categories.find((item) => item.id === editor.value?.id);
                if (!value) throw new ApiError("server");
                setEditor({ kind: "category", value });
            }
        } catch (error) {
            failure(error);
        } finally {
            setBusy(false);
        }
    }

    async function archive(
        kind: "entity" | "account" | "category",
        record: Entity | Account | Category,
    ) {
        if (busy) return;
        setBusy(true);
        setActionError(null);
        setNotice(false);
        setSavedAccount(null);
        const change = { expected_version: record.version, archived: !record.archived };
        try {
            if (kind === "entity") await updateEntity(session.csrf_token, record.id, change);
            else if (ledgerId && kind === "account")
                await updateAccount(session.csrf_token, ledgerId, record.id, change);
            else if (ledgerId)
                await updateCategory(session.csrf_token, ledgerId, record.id, change);
            setNotice(true);
            setRefresh((value) => value + 1);
        } catch (error) {
            failure(error);
        } finally {
            setBusy(false);
        }
    }

    const accounts = useMemo(
        () => current?.accounts.filter((item) => showArchived || !item.archived) ?? [],
        [current, showArchived],
    );
    const accountBalances = useMemo(
        () => prepareAccountBalances(accounts, current?.balances ?? []),
        [accounts, current],
    );
    const chartLegend = t(
        "占比按同一资产、同一余额方向计算。仅计入当前显示的账户，信用卡只与信用卡比较。",
        "Shares compare visible balances of the same asset and sign. Credit cards are compared with other visible cards.",
    );
    const assetsById = useMemo(
        () => new Map(assets.map((asset) => [asset.asset_id, asset])),
        [assets],
    );
    const categories = current?.categories.filter((item) => showArchived || !item.archived) ?? [];
    const editorTitle =
        editor?.kind === "entity"
            ? editor.value
                ? t("编辑资料", "Edit details")
                : t("新增账本", "New ledger")
            : editor?.kind === "account"
              ? editor.value
                  ? t("编辑账户", "Edit account")
                  : t("新增账户", "New account")
              : editor?.value
                ? t("编辑分类", "Edit category")
                : t("新增分类", "New category");
    const editorKey = editor
        ? `${editor.kind}:${editor.value?.id ?? "new"}:${editor.value?.version ?? 0}`
        : "";
    const pageEditorKey = editor?.kind === "account" ? "" : editorKey;
    useEffect(() => {
        if (pageEditorKey) document.getElementById("business-title")?.focus();
    }, [pageEditorKey]);

    function navigate(item: View) {
        setView(item);
        setDraftTarget(null);
        setFileOperation(null);
        setActionError(null);
        setNotice(false);
    }

    return (
        <div className="business-layout">
            <aside className="business-sidebar" aria-label={t("管理空间", "Workspace")}>
                <div className="business-profile">
                    <span className="avatar">{session.user.username.charAt(0).toUpperCase()}</span>
                    <div>
                        <strong data-testid="current-username">{session.user.username}</strong>
                        <small>{t("私人财务空间", "Private financial space")}</small>
                    </div>
                </div>
                <div className="ledger-picker field">
                    <label htmlFor="active-ledger">{t("账本", "Ledger")}</label>
                    <div className="ledger-select">
                        {entity && <EntityMark entity={entity} compact />}
                        <select
                            id="active-ledger"
                            value={selectedId}
                            disabled={loading || busy || !!editor || navigationLocked}
                            onChange={(event) => {
                                setSelectedId(event.target.value);
                                setDraftTarget(null);
                                setFileOperation(null);
                                setActionError(null);
                                setNotice(false);
                            }}
                        >
                            <option value="" disabled>
                                {t("选择账本", "Choose a ledger")}
                            </option>
                            {visibleEntities.map((item) => (
                                <option key={item.id} value={item.id}>
                                    {item.name}
                                    {item.archived ? t("（已归档）", " (archived)") : ""}
                                </option>
                            ))}
                        </select>
                    </div>
                </div>
                <button
                    className="new-ledger-button"
                    disabled={busy || !!editor || loading || navigationLocked}
                    onClick={() => openEditor({ kind: "entity" })}
                >
                    <span aria-hidden="true">＋ </span>
                    {t("新增账本", "New ledger")}
                </button>
                <WorkspaceNavigation
                    locale={locale}
                    labels={labels}
                    view={view}
                    disabled={busy || !!editor || navigationLocked}
                    onSelect={navigate}
                />
            </aside>
            <main id="main" className="business-main">
                <OcrCopyStatus
                    copies={copies}
                    canResume={entities.some((item) => item.ledger.id === copy.context?.ledger)}
                    session={session}
                    locale={locale}
                    onUnauthorized={onUnauthorized}
                    onResume={() => {
                        const source = entities.find(
                            (item) => item.ledger.id === copy.context?.ledger,
                        );
                        if (source) {
                            setSelectedId(source.id);
                            setView("ocr");
                        }
                    }}
                />
                <ConfirmationStatus
                    controller={confirmations}
                    session={session}
                    locale={locale}
                    onUnauthorized={onUnauthorized}
                />
                <header className="business-heading">
                    <div>
                        {entity && (
                            <div className="ledger-heading-identity">
                                <EntityMark entity={entity} compact />
                                <span>
                                    {entity.kind === "company"
                                        ? t("公司账本", "Company ledger")
                                        : t("个人账本", "Personal ledger")}
                                    {" · "}
                                    {entity.name}
                                </span>
                            </div>
                        )}
                        <h1 id="business-title" tabIndex={-1}>
                            {pageEditorKey ? editorTitle : labels[view]}
                        </h1>
                    </div>
                    {!editor && !navigationLocked && (
                        <button
                            className="secondary-button"
                            disabled={loading || ledgerLoading || busy}
                            onClick={reload}
                        >
                            {t("刷新", "Refresh")}
                        </button>
                    )}
                </header>
                {loadError !== null && (
                    <div className="inline-error" role="alert">
                        <p>{businessError(loadError, locale)}</p>
                        <button
                            type="button"
                            disabled={loading || ledgerLoading || busy}
                            onClick={reload}
                        >
                            {t("重试读取", "Retry loading")}
                        </button>
                    </div>
                )}
                {!editor && errorText && (
                    <p className="inline-error" role="alert">
                        {errorText}
                    </p>
                )}
                {notice && !editor && (
                    <p className="save-notice" role="status">
                        {savedAccount
                            ? t("账户已保存。", "Account saved.")
                            : t("已保存。", "Saved.")}
                    </p>
                )}
                {cardDetails && ledgerId === cardDetails.ledger_id && (
                    <CardDetailsDrawer
                        key={cardDetails.id}
                        account={cardDetails}
                        locale={locale}
                        languageControl={accountEditorLanguageControl}
                        onClose={closeCardDetails}
                        onReveal={async (signal) =>
                            (
                                await revealCardNumber(
                                    session.csrf_token,
                                    ledgerId,
                                    cardDetails.id,
                                    signal,
                                )
                            ).card_number
                        }
                        onUnauthorized={onUnauthorized}
                    />
                )}
                {editor?.kind === "account" && (
                    <AccountDrawer
                        title={editorTitle}
                        busy={busy}
                        onCancel={closeEditor}
                        languageControl={accountEditorLanguageControl}
                    >
                        <AccountForm
                            key={editorKey}
                            locale={locale}
                            assets={assets}
                            account={editor.value}
                            defaultBankRegion={entity?.country_code}
                            busy={busy}
                            error={errorText}
                            onSubmit={(body) => void save(body)}
                            onCancel={closeEditor}
                            onReload={
                                editor.value &&
                                actionError instanceof ApiError &&
                                actionError.status === 409
                                    ? () => void reloadEditor()
                                    : undefined
                            }
                        />
                    </AccountDrawer>
                )}
                {editor && editor.kind !== "account" ? (
                    <section className="business-panel form-panel">
                        {editor.kind === "entity" && (
                            <EntityForm
                                key={editorKey}
                                locale={locale}
                                assets={assets}
                                entity={editor.value}
                                busy={busy}
                                error={errorText}
                                onSubmit={(body) => void save(body)}
                                onCancel={closeEditor}
                            />
                        )}
                        {editor.kind === "category" && (
                            <CategoryForm
                                key={editorKey}
                                locale={locale}
                                category={editor.value}
                                categories={current?.categories ?? []}
                                busy={busy}
                                error={errorText}
                                onSubmit={(body) => void save(body)}
                                onCancel={closeEditor}
                            />
                        )}
                        {editor.value &&
                            actionError instanceof ApiError &&
                            actionError.status === 409 && (
                                <button
                                    className="text-button reload-editor"
                                    disabled={busy}
                                    onClick={() => void reloadEditor()}
                                >
                                    {t("重新载入", "Reload")}
                                </button>
                            )}
                    </section>
                ) : view === "settings" ? (
                    <>
                        <PasswordSettings
                            locale={locale}
                            session={session}
                            onUnauthorized={onUnauthorized}
                            onSessionChanged={onSessionChanged}
                        />
                        <SettingsPanel locale={locale} />
                    </>
                ) : view === "assets" ? (
                    <AssetsPanel
                        session={session}
                        locale={locale}
                        assets={assets}
                        loading={loading}
                        onChanged={reload}
                        onUnauthorized={onUnauthorized}
                        onEditingChange={setFinancialEditing}
                    />
                ) : view === "valuation" ? (
                    <ValuationWorkspace
                        key={session.user.id}
                        locale={locale}
                        session={session}
                        entities={entities}
                        assets={assets}
                        initialLedger={ledgerId}
                        prices={prices}
                        onUnauthorized={onUnauthorized}
                    />
                ) : view === "interledger" ? (
                    <InterledgerPanel
                        key={session.user.id}
                        locale={locale}
                        session={session}
                        entities={entities}
                        assets={assets}
                        controller={interledger}
                        refresh={refresh}
                        onChanged={reload}
                        onUnauthorized={onUnauthorized}
                    />
                ) : view === "platform-transfers" && ledgerId ? (
                    <PlatformTransfersPanel
                        key={`${session.user.id}:${ledgerId}`}
                        locale={locale}
                        session={session}
                        ledgerId={ledgerId}
                        entities={entities}
                        assets={assets}
                        controller={platformTransfers}
                        refresh={refresh}
                        onChanged={reload}
                        onUnauthorized={onUnauthorized}
                    />
                ) : loading && !entities.length ? (
                    <div className="business-panel">
                        <LoadingSkeleton label={t("正在读取账本…", "Loading ledgers…")} />
                    </div>
                ) : !entity ? (
                    <section className="empty-state business-panel">
                        <span className="empty-symbol" aria-hidden="true">
                            ◫
                        </span>
                        <h2>{t("生活与事业，各有一本账。", "A place for life and business.")}</h2>
                        <p>
                            {t(
                                "新建个人或公司账本，选择分类模板，再添加你的付款账户。",
                                "Create a personal or company ledger, choose a category template and add your accounts.",
                            )}
                        </p>
                        <button
                            className="primary-button"
                            disabled={loading || busy || navigationLocked}
                            onClick={() => openEditor({ kind: "entity" })}
                        >
                            {t("创建第一个账本", "Create your first ledger")}
                        </button>
                    </section>
                ) : (
                    <>
                        {entity.archived && (
                            <p className="archive-banner">
                                {t(
                                    "此账本已归档，历史和余额仍可查看。恢复账本后可继续编辑。",
                                    "This ledger is archived. History and balances remain available; restore it to edit.",
                                )}
                            </p>
                        )}
                        {view !== "transactions" &&
                            view !== "files" &&
                            view !== "ocr" &&
                            view !== "recurring" &&
                            view !== "websites" &&
                            view !== "reminders" &&
                            view !== "business-confirmations" &&
                            view !== "business-settlements" &&
                            view !== "business-credits" &&
                            view !== "invoices" && (
                                <label className="archive-toggle">
                                    <input
                                        type="checkbox"
                                        checked={showArchived}
                                        onChange={(event) => setShowArchived(event.target.checked)}
                                    />
                                    {t("显示已归档", "Show archived")}
                                </label>
                            )}
                        {ledgerLoading && (
                            <p className="help-text" role="status">
                                {t("正在读取此账本…", "Loading this ledger…")}
                            </p>
                        )}
                        {view === "invoices" &&
                            (entity.kind === "company" ? (
                                invoiceMode === "profile" ||
                                profile.plan?.ledgerId === entity.ledger.id ? (
                                    <InvoiceProfilePanel
                                        key={`${session.user.id}:${entity.ledger.id}`}
                                        ledgerId={entity.ledger.id}
                                        session={session}
                                        locale={locale}
                                        archived={entity.archived}
                                        controller={invoiceProfiles}
                                        onUnauthorized={onUnauthorized}
                                        onEditing={setInvoiceEditing}
                                        onClose={() => setInvoiceMode("history")}
                                    />
                                ) : invoiceMode === "issue" ||
                                  invoice.plan?.ledgerId === entity.ledger.id ? (
                                    <InvoiceIssuePanel
                                        key={`${session.user.id}:${entity.ledger.id}`}
                                        ledgerId={entity.ledger.id}
                                        locale={locale}
                                        session={session}
                                        assets={assets}
                                        archived={entity.archived}
                                        available={!loading && !ledgerLoading && !!current}
                                        controller={invoices}
                                        onUnauthorized={onUnauthorized}
                                        onEditing={setInvoiceEditing}
                                        onClose={() => setInvoiceMode("history")}
                                    />
                                ) : (
                                    <>
                                        <button
                                            type="button"
                                            className="secondary-button"
                                            disabled={entity.archived || !current}
                                            onClick={() => setInvoiceMode("issue")}
                                        >
                                            {t("签发商业发票", "Issue commercial invoice")}
                                        </button>
                                        <button
                                            type="button"
                                            className="secondary-button"
                                            onClick={() => setInvoiceMode("profile")}
                                        >
                                            {t("管理签发配置", "Manage issuance profiles")}
                                        </button>
                                        <InvoiceHistoryPanel
                                            key={`${session.user.id}:${entity.ledger.id}`}
                                            ledgerId={entity.ledger.id}
                                            locale={locale}
                                            session={session}
                                            onUnauthorized={onUnauthorized}
                                        />
                                    </>
                                )
                            ) : (
                                <p>
                                    {t(
                                        "商业发票仅适用于公司账本。",
                                        "Commercial invoices are available for company ledgers.",
                                    )}
                                </p>
                            ))}
                        {view === "business-credits" && (
                            <BusinessCreditPanel
                                key={`${session.user.id}:${entity.ledger.id}`}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={credits}
                                assets={assets}
                                categories={current?.categories ?? []}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onEditing={setCreditEditing}
                                onUnauthorized={onUnauthorized}
                                onSaved={reload}
                            />
                        )}
                        {view === "business-settlements" && (
                            <BusinessSettlementPanel
                                key={`${session.user.id}:${entity.ledger.id}`}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                accounts={current?.accounts ?? []}
                                onUnauthorized={onUnauthorized}
                                onEditing={setSettlementEditing}
                                session={session}
                                controller={settlements}
                                assets={assets}
                                categories={current?.categories ?? []}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onSaved={reload}
                            />
                        )}
                        {view === "business-confirmations" && (
                            <BusinessConfirmationPanel
                                key={`${session.user.id}:${entity.ledger.id}`}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={businessConfirmations}
                                assets={assets}
                                categories={categories}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onUnauthorized={onUnauthorized}
                                onEditing={setBusinessConfirmationEditing}
                            />
                        )}
                        {view === "reminders" && (
                            <ReminderPanel
                                key={`${session.user.id}:${entity.ledger.id}`}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={reminders}
                                emailController={reminderEmail}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onUnauthorized={onUnauthorized}
                                onEditing={setReminderEditing}
                            />
                        )}
                        {view === "recurring" && (
                            <RecurringPanel
                                key={entity.ledger.id}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={recurring}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onUnauthorized={onUnauthorized}
                                onEditing={setRecurringEditing}
                                onOpenDraft={(id) => {
                                    setDraftTarget({ entityId: entity.id, id });
                                    setView("drafts");
                                }}
                            />
                        )}
                        {view === "drafts" && (
                            <BusinessDraftPanel
                                key={entity.ledger.id}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={drafts}
                                initialId={
                                    draftTarget?.entityId === entity.id ? draftTarget.id : undefined
                                }
                                onFocusFinished={() => setDraftTarget(null)}
                                assets={assets}
                                categories={current?.categories ?? []}
                                archived={entity.archived}
                                dataLoading={loading || ledgerLoading || !current}
                                onUnauthorized={onUnauthorized}
                                onEditing={setDraftEditing}
                            />
                        )}
                        {view === "masters" && (
                            <MasterPanel
                                key={session.user.id + ":" + entity.ledger.id}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={masters}
                                archived={entity.archived}
                                onUnauthorized={onUnauthorized}
                                onEditing={setMasterEditing}
                            />
                        )}
                        {view === "periods" && (
                            <PeriodPanel
                                key={entity.ledger.id}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                session={session}
                                controller={periods}
                                onUnauthorized={onUnauthorized}
                            />
                        )}
                        {view === "controls" && (
                            <ControlBalancesPanel
                                key={entity.ledger.id}
                                ledgerId={entity.ledger.id}
                                locale={locale}
                                assets={assets}
                                onUnauthorized={onUnauthorized}
                            />
                        )}
                        {view === "websites" && current && (
                            <WebsiteWorkspace
                                key={entity.ledger.id}
                                ctx={{
                                    session,
                                    entity,
                                    entities,
                                    accounts: current.accounts,
                                    categories: current.categories,
                                    assets,
                                    locale,
                                    onUnauthorized,
                                    controller: websiteExpenses,
                                    records: websiteRecords,
                                    editTool: (account) =>
                                        openEditor({ kind: "account", value: account }),
                                }}
                                tab={websiteTab}
                                onTab={setWebsiteTab}
                                onChanged={reload}
                            />
                        )}
                        {view === "transactions" && !financialEditing && (
                            <button
                                className="secondary-button"
                                disabled={navigationLocked}
                                onClick={() => {
                                    setWebsiteTab("spend");
                                    navigate("websites");
                                }}
                            >
                                {t("登记网站支出", "Record website expense")}
                            </button>
                        )}
                        {view === "transactions" && (
                            <TransactionsPanel
                                key={entity.ledger.id}
                                session={session}
                                locale={locale}
                                entity={entity}
                                accounts={current?.accounts ?? []}
                                assets={assets}
                                categories={current?.categories ?? []}
                                controller={commands}
                                onFiles={(operationId) => {
                                    setFileOperation(operationId);
                                    setView("files");
                                }}
                                dataLoading={loading || ledgerLoading || !current}
                                onChanged={reload}
                                onUnauthorized={onUnauthorized}
                                onEditingChange={setFinancialEditing}
                            />
                        )}
                        {view === "ocr" && (
                            <OcrPanel
                                key={entity.ledger.id}
                                session={session}
                                locale={locale}
                                entity={entity}
                                jobs={ocrJobs}
                                controller={confirmations}
                                copies={copies}
                                entities={entities}
                                accounts={current?.accounts ?? []}
                                assets={assets}
                                categories={current?.categories ?? []}
                                dataLoading={loading || ledgerLoading || !current}
                                onUnauthorized={onUnauthorized}
                                onEditingChange={setOcrEditing}
                            />
                        )}
                        {view === "files" && (
                            <FilesPanel
                                key={`${entity.ledger.id}:${fileOperation ?? "all"}`}
                                session={session}
                                locale={locale}
                                entity={entity}
                                operationId={fileOperation}
                                controller={uploads}
                                onUnauthorized={onUnauthorized}
                                onEditingChange={setFileEditing}
                                onClose={
                                    fileOperation
                                        ? () => {
                                              const target = `files-button-${fileOperation}`;
                                              setFileOperation(null);
                                              setView("transactions");
                                              requestAnimationFrame(() =>
                                                  (
                                                      document.getElementById(target) ??
                                                      document.getElementById("business-title")
                                                  )?.focus(),
                                              );
                                          }
                                        : undefined
                                }
                            />
                        )}
                        {view === "overview" && (
                            <>
                                <WebsiteAgenda
                                    key={entity.ledger.id}
                                    ledger={entity.ledger.id}
                                    refresh={refresh}
                                    locale={locale}
                                    onUnauthorized={onUnauthorized}
                                    onOpen={() => {
                                        setWebsiteTab("subscriptions");
                                        navigate("websites");
                                    }}
                                />
                                <Dashboard
                                    entity={entity}
                                    locale={locale}
                                    refresh={refresh}
                                    disableNavigation={busy || navigationLocked}
                                    onNavigate={navigate}
                                    onUnauthorized={onUnauthorized}
                                />
                                <section className="business-panel">
                                    <div className="section-heading">
                                        <h2>{t("账户余额", "Account balances")}</h2>
                                        <button
                                            className="secondary-button"
                                            disabled={
                                                entity.archived || busy || ledgerLoading || loading
                                            }
                                            onClick={() => openEditor({ kind: "account" })}
                                        >
                                            {t("新增账户", "New account")}
                                        </button>
                                    </div>
                                    {!current ? null : !current.accounts.length ? (
                                        <p className="empty-copy">
                                            {t(
                                                "还没有账户。添加银行、现金或付款平台账户。",
                                                "No accounts yet. Add a bank, cash or payment platform account.",
                                            )}
                                        </p>
                                    ) : !accountBalances.size ? (
                                        <p className="empty-copy">
                                            {t(
                                                "当前筛选下没有可显示的余额。",
                                                "No balances match this selection.",
                                            )}
                                        </p>
                                    ) : (
                                        <div className="balance-list">
                                            {accounts.flatMap((account) =>
                                                (accountBalances.get(account.id) ?? []).map(
                                                    ({ balance, chart }) => {
                                                        const asset = assetsById.get(
                                                            balance.asset_id,
                                                        );
                                                        const suffix = maskCardNumber(account);
                                                        return (
                                                            <div
                                                                className="balance-row overview-balance"
                                                                key={`${account.id}:${balance.asset_id}`}
                                                            >
                                                                <span className="overview-balance-name">
                                                                    <AccountIdentityIcon
                                                                        account={account}
                                                                        compact
                                                                    />
                                                                    <span>
                                                                        <span>
                                                                            {account.name}
                                                                            {suffix && (
                                                                                <small>
                                                                                    {" "}
                                                                                    · {suffix}
                                                                                </small>
                                                                            )}
                                                                        </span>
                                                                        <small className="icon-label">
                                                                            {asset && (
                                                                                <AssetIcon
                                                                                    asset={asset}
                                                                                    compact
                                                                                />
                                                                            )}
                                                                            {balance.asset_id}
                                                                            {account.archived &&
                                                                                ` · ${t("已归档", "Archived")}`}
                                                                            {(!balance.asset_enabled ||
                                                                                !balance.link_enabled) &&
                                                                                ` · ${t("已停用", "Disabled")}`}
                                                                        </small>
                                                                    </span>
                                                                </span>
                                                                <div className="overview-chart">
                                                                    <AccountBalanceChart
                                                                        chart={chart}
                                                                        locale={locale}
                                                                    />
                                                                </div>
                                                                <strong
                                                                    className="money-quantity ui-amount"
                                                                    data-negative={balance.amount.startsWith(
                                                                        "-",
                                                                    )}
                                                                    tabIndex={0}
                                                                    aria-label={`${balance.asset_id} ${balance.amount}`}
                                                                >
                                                                    {formatAssetAmount(
                                                                        balance.amount,
                                                                        balance.asset_id,
                                                                        locale,
                                                                    )}
                                                                </strong>
                                                            </div>
                                                        );
                                                    },
                                                ),
                                            )}
                                        </div>
                                    )}
                                    {accountBalances.size > 0 && (
                                        <p className="balance-legend">{chartLegend}</p>
                                    )}
                                </section>
                            </>
                        )}
                        {view === "accounts" && (
                            <section className="business-panel">
                                <div className="section-heading">
                                    <h2>{t("付款与收款账户", "Payment accounts")}</h2>
                                    <button
                                        className="primary-button"
                                        disabled={
                                            entity.archived || busy || ledgerLoading || loading
                                        }
                                        onClick={() => openEditor({ kind: "account" })}
                                    >
                                        {t("新增账户", "New account")}
                                    </button>
                                </div>
                                <div className="funding-grid">
                                    {accounts.map((account) => (
                                        <AccountCard
                                            key={account.id}
                                            account={account}
                                            assets={assetsById}
                                            recentlySaved={
                                                notice &&
                                                account.id === savedAccount?.id &&
                                                account.version === savedAccount.version
                                            }
                                            rows={accountBalances.get(account.id) ?? []}
                                            locale={locale}
                                            disabled={
                                                entity.archived || busy || ledgerLoading || loading
                                            }
                                            onEdit={() =>
                                                openEditor({ kind: "account", value: account })
                                            }
                                            onDetails={() => viewCardDetails(account)}
                                            onArchive={() => void archive("account", account)}
                                        />
                                    ))}
                                </div>
                                {!accounts.length && (
                                    <p className="empty-copy">
                                        {t(
                                            "这个账本还没有可显示的账户。",
                                            "There are no accounts to show in this ledger.",
                                        )}
                                    </p>
                                )}
                                {accountBalances.size > 0 && (
                                    <p className="balance-legend">{chartLegend}</p>
                                )}
                            </section>
                        )}
                        {view === "categories" && (
                            <section className="business-panel">
                                <div className="section-heading">
                                    <h2>{t("分类管理", "Manage categories")}</h2>
                                    <button
                                        className="primary-button"
                                        disabled={
                                            entity.archived || busy || ledgerLoading || loading
                                        }
                                        onClick={() => openEditor({ kind: "category" })}
                                    >
                                        {t("新增分类", "New category")}
                                    </button>
                                </div>
                                <p className="help-text">
                                    {t(
                                        "分类只属于当前账本。归档会保留已有记录的引用。",
                                        "Categories belong to this ledger. Archiving preserves historical references.",
                                    )}
                                </p>
                                <div className="category-list">
                                    {categories.map((category) => (
                                        <article
                                            className="category-row"
                                            key={category.id}
                                            data-testid={`category-${category.id}`}
                                        >
                                            <div
                                                className={`category-marker ${category.kind}`}
                                                aria-hidden="true"
                                            >
                                                {category.kind === "income" ? "+" : "−"}
                                            </div>
                                            <div className="category-title">
                                                <h3>
                                                    {locale === "en"
                                                        ? category.name_en || category.name
                                                        : category.name}
                                                </h3>
                                                <p>
                                                    {category.kind === "income"
                                                        ? t("收入", "Income")
                                                        : t("支出", "Expense")}
                                                    {category.parent_id && (
                                                        <>
                                                            {" "}
                                                            ·{" "}
                                                            {
                                                                current?.categories.find(
                                                                    (item) =>
                                                                        item.id ===
                                                                        category.parent_id,
                                                                )?.name
                                                            }
                                                        </>
                                                    )}
                                                    {category.archived && (
                                                        <> · {t("已归档", "Archived")}</>
                                                    )}
                                                </p>
                                            </div>
                                            <div className="row-actions">
                                                <button
                                                    disabled={
                                                        entity.archived ||
                                                        busy ||
                                                        ledgerLoading ||
                                                        loading
                                                    }
                                                    onClick={() =>
                                                        openEditor({
                                                            kind: "category",
                                                            value: category,
                                                        })
                                                    }
                                                >
                                                    {t("编辑", "Edit")}
                                                </button>
                                                <button
                                                    disabled={
                                                        entity.archived ||
                                                        busy ||
                                                        ledgerLoading ||
                                                        loading
                                                    }
                                                    onClick={() =>
                                                        void archive("category", category)
                                                    }
                                                >
                                                    {category.archived
                                                        ? t("恢复", "Restore")
                                                        : t("归档", "Archive")}
                                                </button>
                                            </div>
                                        </article>
                                    ))}
                                </div>
                                {!categories.length && (
                                    <p className="empty-copy">
                                        {t(
                                            "还没有分类。你可以添加收入或支出分类。",
                                            "No categories yet. Add an income or expense category.",
                                        )}
                                    </p>
                                )}
                            </section>
                        )}
                        {view === "details" && (
                            <section className="business-panel">
                                <div className="section-heading">
                                    <div className="entity-detail-title">
                                        <EntityMark entity={entity} />
                                        <h2>{entity.name}</h2>
                                    </div>
                                    <button
                                        className="primary-button"
                                        disabled={busy || entity.archived || loading}
                                        onClick={() =>
                                            openEditor({ kind: "entity", value: entity })
                                        }
                                    >
                                        {t("编辑资料", "Edit details")}
                                    </button>
                                </div>
                                <dl className="profile-details">
                                    <div>
                                        <dt>{t("账本类型", "Ledger type")}</dt>
                                        <dd>
                                            {entity.kind === "company"
                                                ? t("公司", "Company")
                                                : t("个人", "Personal")}
                                        </dd>
                                    </div>
                                    {entity.legal_name && (
                                        <div>
                                            <dt>{t("法定名称", "Legal name")}</dt>
                                            <dd>{entity.legal_name}</dd>
                                        </div>
                                    )}
                                    {entity.country_code && (
                                        <div>
                                            <dt>{t("注册地区", "Jurisdiction")}</dt>
                                            <dd>
                                                {REGIONS[entity.country_code as CountryCode]?.name[
                                                    locale
                                                ] ?? entity.country_code}
                                                {entity.region_code
                                                    ? ` · ${entity.region_code}`
                                                    : ""}
                                            </dd>
                                        </div>
                                    )}
                                    {entity.registration_date && (
                                        <div>
                                            <dt>{t("登记日期", "Registration date")}</dt>
                                            <dd>{entity.registration_date}</dd>
                                        </div>
                                    )}
                                    <div>
                                        <dt>{t("基础币种", "Base currency")}</dt>
                                        <dd>{entity.ledger.base_asset_id}</dd>
                                    </div>
                                    {Object.entries(entity.details).map(([key, value]) => (
                                        <div key={key}>
                                            <dt>
                                                {[
                                                    ...(entity.country_code
                                                        ? (REGIONS[
                                                              entity.country_code as CountryCode
                                                          ]?.fields ?? [])
                                                        : []),
                                                    ...COMPANY_CONTACT_FIELDS,
                                                ].find((field) => field.key === key)?.label[
                                                    locale
                                                ] ?? key}
                                            </dt>
                                            <dd>{value}</dd>
                                        </div>
                                    ))}
                                </dl>
                                <div className="form-actions">
                                    <button
                                        className="secondary-button"
                                        disabled={busy || loading}
                                        onClick={() => {
                                            setFileOperation(null);
                                            setView("files");
                                        }}
                                    >
                                        {entity.kind === "company"
                                            ? t("公司证件与票据", "Company documents")
                                            : t("个人票据", "Personal documents")}
                                    </button>
                                </div>
                                <div className="archive-section">
                                    <p className="help-text">
                                        {t(
                                            "归档保留资料、余额及历史，并暂停此账本的新操作。",
                                            "Archiving retains details, balances and history, and pauses new ledger activity.",
                                        )}
                                    </p>
                                    <button
                                        className="secondary-button"
                                        disabled={busy || loading}
                                        onClick={() => void archive("entity", entity)}
                                    >
                                        {entity.archived
                                            ? t("恢复账本", "Restore ledger")
                                            : t("归档账本", "Archive ledger")}
                                    </button>
                                </div>
                            </section>
                        )}
                    </>
                )}
            </main>
        </div>
    );
}
