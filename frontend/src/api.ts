import type { DisputeCase, HealthStatus, PolicyClause, PresetScenario, SmsReceipt } from "./types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => jsonFetch<HealthStatus>("/api/health"),
  presets: () => jsonFetch<PresetScenario[]>("/api/presets"),
  listCases: () => jsonFetch<DisputeCase[]>("/api/cases"),
  getCase: (id: string) => jsonFetch<DisputeCase>(`/api/cases/${id}`),
  createCase: (payload: Record<string, unknown>) =>
    jsonFetch<DisputeCase>("/api/cases", { method: "POST", body: JSON.stringify(payload) }),
  dispatchCall: (id: string, toNumber: string) =>
    jsonFetch<{ mode: string; call_sid: string; status: string }>(
      `/api/cases/${id}/dispatch?to_number=${encodeURIComponent(toNumber)}`,
      { method: "POST" }
    ),
  sendSteer: (id: string, instruction: string) =>
    jsonFetch<{ ok: boolean; steer_queue: string[] }>(`/api/cases/${id}/steer`, {
      method: "POST",
      body: JSON.stringify({ instruction }),
    }),
  approveSettlement: (id: string, pin: string, recipientPhone: string) =>
    jsonFetch<{ ok: boolean; receipt: SmsReceipt }>(`/api/cases/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ pin, recipient_phone: recipientPhone }),
    }),
  rejectSettlement: (id: string) =>
    jsonFetch<{ ok: boolean }>(`/api/cases/${id}/reject`, { method: "POST" }),
  takeoverCall: (id: string) =>
    jsonFetch<{ mode: string; status: string }>(`/api/cases/${id}/takeover`, { method: "POST" }),
  uploadPolicy: async (caseId: string, policyTitle: string, policyText: string, file?: File | null) => {
    const form = new FormData();
    form.append("case_id", caseId);
    form.append("policy_title", policyTitle);
    form.append("policy_text", policyText);
    if (file) form.append("file", file);
    const res = await fetch("/api/vault/upload", { method: "POST", body: form });
    if (!res.ok) throw new Error(await res.text());
    return res.json() as Promise<{ ok: boolean; clauses: PolicyClause[] }>;
  },
  queryVault: (caseId: string, query: string) =>
    jsonFetch<{ matches: PolicyClause[] }>("/api/vault/query", {
      method: "POST",
      body: JSON.stringify({ case_id: caseId, query }),
    }),
  ledger: () => jsonFetch<{ cases: DisputeCase[]; receipts: SmsReceipt[] }>("/api/ledger"),
  twilioToken: () =>
    jsonFetch<{ configured: boolean; identity: string; token: string; reason: string }>("/api/twilio/token"),
};

export function wsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}
