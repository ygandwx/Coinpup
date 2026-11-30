import { ApiError } from "./api";
import type { Locale } from "./i18n";

export function businessError(error: unknown, locale: Locale): string {
    const t = (zh: string, en: string) => (locale === "zh" ? zh : en);
    if (!(error instanceof ApiError))
        return t("暂时无法完成操作，请重试。", "This action could not be completed. Please retry.");
    if (error.kind === "network")
        return t(
            "连接中断，保存结果可能尚未确认。请刷新列表核对后重试。",
            "The connection was interrupted. Check the refreshed list before retrying an unconfirmed save.",
        );
    if (error.code === "version_conflict")
        return t(
            "这条记录已被修改。你的输入已保留；选择“重新载入”会替换当前输入。",
            "This record changed elsewhere. Your input is preserved; Reload replaces it with the latest record.",
        );
    const websiteErrors: Record<string, [string, string]> = {
        payment_tool_inactive: [
            "这个支付工具已停用或到期。请明确选择本次实际付款的工具。",
            "This payment tool is unavailable. Select the tool actually used for this charge.",
        ],
        payment_tool_replacement_required: [
            "请选择替代工具，或先逐项结束当前绑定并处理有效订阅。",
            "Select a replacement or resolve the current bindings and active subscriptions first.",
        ],
        replacement_asset_unavailable: [
            "替代工具需要支持所有有效订阅的入账币种。",
            "Enable each active subscription’s charged currency on the replacement tool.",
        ],
        interledger_disabled: [
            "请先在“代付与偿还”中启用跨主体代付。",
            "Enable interledger advances under Advances and repayments first.",
        ],
        expense_plan_calendar: [
            "此计划已生成周期。更改计划日或频率需新建事项。",
            "This schedule has generated occurrences. Create a new item to change the anchor or frequency.",
        ],
        expense_defer_date: ["延期日必须晚于今天。", "Select a future deferral date."],
        expense_deferred: [
            "需等到延期日再恢复事项。",
            "Resume the item on or after its deferral date.",
        ],
        card_annual_fee: [
            "请同时设置年费金额和日期。",
            "Enter the annual fee amount and annual fee date together.",
        ],
        amount_mismatch: [
            "同币种的原币和扣款本金必须一致，手续费另填。",
            "The original and charged principal must match for the same currency. Enter the fee separately.",
        ],
        website_account_inactive: ["请选择有效网站账号。", "Choose an active website account."],
        website_archived: [
            "请先恢复网站或选择其他网站。",
            "Restore this website or choose another one.",
        ],
    };
    if (error.code && Object.hasOwn(websiteErrors, error.code))
        return t(...websiteErrors[error.code]);
    if (error.code === "invalid_crypto_platform")
        return t(
            "请检查平台名称、托管方式和平台资料。",
            "Check the platform name, custody mode, and platform details.",
        );
    if (error.code === "duplicate_crypto_platform")
        return t(
            "此账本已有关联该平台的账户。请检查现有和已归档账户。",
            "This ledger already has an account for this platform. Check current and archived accounts.",
        );
    if (error.code === "invalid_crypto_asset_details")
        return t(
            "请检查币种资料。充值地址和 Memo／Tag 须与所选网络相符。",
            "Check the coin details. The deposit address and memo or tag must match the selected network.",
        );
    if (error.code === "invalid_card_details")
        return t(
            "请检查卡号、有效期和其他卡片资料。请勿填写安全码或 PIN。",
            "Check the card number, expiration date and card details. Leave security codes and PINs out.",
        );
    if (error.code === "period_closed")
        return t(
            "交易日或归属日位于已结账期间。请先在“结账与重开”中填写理由重开。",
            "The transaction or recognition date is closed. Reopen it with a reason in Period closing first.",
        );
    if (error.code === "invalid_period_transition")
        return t(
            "结账不能后退截止日；重开必须缩小截止日或解除关闭。",
            "Closing cannot move the cutoff backward. Reopening must reduce or remove it.",
        );
    if (error.code === "opening_exists")
        return t(
            "此账户和资产已有期初记录。请在流水中核对原记录。",
            "This account and asset already have an opening entry. Check the original transaction.",
        );
    if (error.code === "operation_cancelled")
        return t(
            "此记录已取消，无法再次更正或取消。仍可查看原记录和版本历史。",
            "This entry is already cancelled and cannot be changed again. Its original content and history remain available.",
        );
    if (error.code === "duplicate_record" || error.status === 409)
        return t(
            "记录状态已变化或已经存在。请刷新核对，当前输入已保留。",
            "The record changed or already exists. Refresh to check; your input is preserved.",
        );
    if (error.status === 422)
        return t(
            "请检查必填内容、金额精度和所选账本的有效账户或分类。",
            "Check required fields, amount precision and the available accounts or categories in this ledger.",
        );
    if (error.status === 404)
        return t("找不到这条记录，请刷新列表。", "This record was not found. Refresh the list.");
    if (error.kind === "forbidden")
        return t(
            "当前操作未获允许，请重新登录后重试。",
            "This action is not permitted. Sign in again and retry.",
        );
    return t("服务暂时不可用，请稍后重试。", "The service is unavailable. Please retry later.");
}
