import { ApiError, writeJson } from "./api";
import type { Session } from "./api";
import type { components } from "./generated/openapi";
import { parseAmount } from "./money";
import { VersionedMasterController } from "./versioned-master-controller";
import type { MasterIdentity } from "./versioned-master-controller";

type Contract = components["schemas"];
export type ChargeBody = Contract["WebsiteExpenseCreate"];
export type ChargeReceipt = Contract["WebsiteExpenseReceipt"];
type Plan = MasterIdentity &
    Readonly<{ key: string; draftId: string | null; websiteId: string | null }>;
const uuid = /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/iu;
const identifier = (item: unknown) => typeof item === "string" && uuid.test(item);
export function chargeMatches(result: unknown, plan: Plan): result is ChargeReceipt {
    if (!result || typeof result !== "object") return false;
    const r = result as ChargeReceipt,
        b: ChargeBody = JSON.parse(plan.bodyJson);
    try {
        return (
            r.ledger_id === plan.ledgerId &&
            r.id === plan.id &&
            r.draft_id === plan.draftId &&
            (r.website_account_id ?? null) === (b.website_account_id ?? null) &&
            r.website_id === plan.websiteId &&
            r.beneficiary_ledger_id === b.beneficiary_ledger_id &&
            r.payer_ledger_id === b.payer_ledger_id &&
            r.payment_tool_id === b.payment_tool_id &&
            r.category_id === b.category_id &&
            r.transaction_date === b.transaction_date &&
            r.original_asset_id === b.original_asset_id &&
            r.booked_asset_id === b.booked_asset_id &&
            parseAmount(r.original_amount, 18) === parseAmount(b.original_amount, 18) &&
            parseAmount(r.booked_amount, 18) === parseAmount(b.booked_amount, 18) &&
            (r.expected_version ?? null) === (b.expected_version ?? null) &&
            typeof r.fee_amount === "string" &&
            parseAmount(r.fee_amount, 18) === parseAmount(b.fee_amount ?? "0", 18) &&
            identifier(r.operation_id) &&
            (b.beneficiary_ledger_id !== b.payer_ledger_id
                ? identifier(r.advance_id)
                : r.advance_id === null) &&
            (b.payer_ledger_id !== b.beneficiary_ledger_id &&
            parseAmount(b.fee_amount ?? "0", 18) > 0n
                ? identifier(r.fee_operation_id) &&
                  identifier(r.fee_advance_id) &&
                  r.fee_operation_id !== r.operation_id &&
                  r.advance_id !== r.fee_advance_id
                : r.fee_operation_id === null && r.fee_advance_id === null)
        );
    } catch {
        return false;
    }
}
type Send = (s: Session, p: Plan) => Promise<unknown>;
export class PendingWebsiteExpense extends VersionedMasterController<Plan, ChargeReceipt> {
    constructor(
        send: Send = (s, p) =>
            writeJson(
                `/api/v1/ledgers/${p.ledgerId}/${p.draftId ? `expense-drafts/${p.draftId}/confirm` : "website-expenses"}`,
                s.csrf_token,
                JSON.parse(p.bodyJson),
                "POST",
                p.key,
            ),
    ) {
        super({
            send,
            scoped: chargeMatches,
            matches: () => true,
            capture: (r) => Object.freeze({ ...r }),
        });
    }
    post(
        session: Session,
        ledger: string,
        draftId: string | null,
        body: ChargeBody,
        originalScale: number,
        bookedScale: number,
        websiteId: string | null,
    ) {
        return this.begin(session, () => {
            if (body.website_account_id ? !identifier(websiteId) : websiteId !== null)
                throw new ApiError("server", 422, "invalid_source");
            try {
                if (
                    parseAmount(body.original_amount, originalScale) <= 0n ||
                    parseAmount(body.booked_amount, bookedScale) <= 0n ||
                    parseAmount(body.fee_amount ?? "0", bookedScale) < 0n
                )
                    throw new Error();
            } catch {
                throw new ApiError("server", 422, "amount_precision");
            }
            return {
                ownerId: String(session.user.id),
                ledgerId: ledger,
                id: body.id,
                key: crypto.randomUUID(),
                draftId,
                websiteId,
                bodyJson: JSON.stringify(body),
            };
        });
    }
}
