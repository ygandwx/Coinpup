import { ApiError, readJson, writeJson } from "./api";
import type { Session } from "./api";
import { parseAmount } from "./money";
import { VersionedMasterController } from "./versioned-master-controller";
import type { MasterIdentity } from "./versioned-master-controller";

export type WriteMethod = "PUT" | "POST" | "DELETE";
type Reviewed = MasterIdentity &
    Readonly<{ path: string; method: WriteMethod; tab: "cards" | "subscriptions" | "directory" }>;
type Reply = Record<string, unknown>;
function address(p: Reviewed) {
    return "/api/v1/ledgers/" + encodeURIComponent(p.ledgerId) + "/";
}
function scoped(v: unknown, p: Reviewed): v is Reply {
    if (!v || typeof v !== "object") return false;
    const r = v as Reply;
    if (p.method === "DELETE") return r.id === p.id;
    if (p.tab === "cards")
        return (
            r.ledger_id === p.ledgerId &&
            r.payment_tool_id === p.id &&
            typeof r.preview_token === "string" &&
            Array.isArray(r.history)
        );
    return r.id === p.id && r.ledger_id === p.ledgerId && Number.isInteger(r.version);
}
function matches(r: Reply, p: Reviewed) {
    if (p.method === "DELETE") return true;
    const b = JSON.parse(p.bodyJson);
    if (p.path.endsWith("/lifecycle")) {
        if (r.status !== b.status || r.preview_token === b.preview_token) return false;
        const last = Array.isArray(r.history) ? r.history[0] : null;
        return (
            !!last &&
            last.status === b.status &&
            last.reason === b.reason &&
            last.replacement_tool_id === (b.replacement_tool_id ?? null)
        );
    }
    const expectedVersion = b.expected_version ?? 0;
    if (r.version !== expectedVersion + 1) return false;
    if (p.path.endsWith("/bindings")) {
        const binding = r.current_binding as Record<string, unknown> | null;
        return b.payment_tool_id
            ? binding?.payment_tool_id === b.payment_tool_id &&
                  binding?.payer_ledger_id === b.payer_ledger_id
            : binding === null;
    }
    if (p.path.endsWith("/not-charged")) return r.status === "not_charged";
    if (p.path.endsWith("/state"))
        return (
            r.status === "finished" ||
            (r.status === b.status && r.defer_until === (b.defer_until ?? null))
        );
    return Object.keys(b).every((k) => {
        if (k === "expected_version") return true;
        if (k === "payer_ledger_id" && b[k] === null) return r[k] === p.ledgerId;
        if (k === "reminder_days")
            return (
                Array.isArray(r[k]) &&
                r[k].join(",") === [...new Set<number>(b[k])].sort((a, b) => b - a).join(",")
            );
        if (k === "estimated_amount" && typeof b[k] === "string" && typeof r[k] === "string") {
            try {
                return parseAmount(r[k], 18) === parseAmount(b[k], 18);
            } catch {
                return false;
            }
        }
        return b[k] === r[k];
    });
}
export class PendingWebsiteRecord extends VersionedMasterController<Reviewed, Reply> {
    constructor() {
        super({
            send: async (s, p) => {
                try {
                    return await writeJson(
                        address(p) + p.path,
                        s.csrf_token,
                        JSON.parse(p.bodyJson) ?? undefined,
                        p.method,
                    );
                } catch (e) {
                    if (
                        e instanceof ApiError &&
                        ((p.method === "DELETE" && e.status === 404) || e.code === "impact_changed")
                    )
                        throw new ApiError("server", 409, "version_conflict");
                    throw e;
                }
            },
            scoped,
            matches,
            capture: (r) => Object.freeze(structuredClone(r)),
            create: (p) => !p.path.includes("/"),
            changed: (r, p) =>
                p.method === "DELETE" ||
                (p.tab === "cards"
                    ? r.preview_token !== JSON.parse(p.bodyJson).preview_token
                    : typeof r.version === "number" &&
                      r.version > JSON.parse(p.bodyJson).expected_version),
            read: async (p) => {
                if (p.tab === "cards") return readJson(address(p) + `payment-tools/${p.id}/impact`);
                const collection = p.path.split("/")[0];
                for (let offset = 0; offset <= 100000; offset += 100) {
                    const page = await readJson<Reply[]>(
                        address(p) + collection + `?limit=100&offset=${offset}`,
                    );
                    const found = page.find((r) => r.id === p.id);
                    if (found) return found;
                    if (page.length < 100) break;
                }
                // A confirmed absence after a stale delete invites the user to inspect the conflict.
                if (p.method === "DELETE") return { id: p.id };
                throw new ApiError("server", 404, "not_found");
            },
        });
    }
    save(s: Session, ledgerId: string, path: string, body: unknown, method: WriteMethod) {
        return this.begin(s, () => {
            const parts = path.split(/[/?]/u);
            const id = parts[1] || (body as { id?: string } | undefined)?.id;
            if (!id) throw new ApiError("server", 422);
            return {
                ownerId: String(s.user.id),
                ledgerId,
                id,
                path,
                method,
                bodyJson: JSON.stringify(body ?? null),
                tab:
                    parts[0] === "payment-tools"
                        ? "cards"
                        : parts[0].startsWith("expense-")
                          ? "subscriptions"
                          : "directory",
            };
        });
    }
}
