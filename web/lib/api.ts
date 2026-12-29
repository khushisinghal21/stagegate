export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Severity = "critical" | "major" | "minor";
export type StageStatus = "open" | "held" | "released";
export type DecisionStatus = "release" | "partial" | "hold";

export interface ProjectSummary {
  id: number; name: string; city: string; contractor: string;
  stages: number; released: number; held: number; amount_paise: number;
}

export interface Stage {
  id: number; seq: number; name: string; amount_paise: number;
  planned_end: string; actual_end: string | null; status: StageStatus;
  last_decision: DecisionStatus | null; last_reasons: string[] | null; decided_at: string | null;
  payout_paise: number | null; retention_paise: number | null; penalty_paise: number | null;
  checks: number;
}

export interface Project {
  id: number; name: string; city: string; contractor: string; stages: Stage[];
  ledger: { ok: boolean; entries: number; broken_at_ledger_id: number | null };
}

export interface Check {
  id: number; code: string; title: string; severity: Severity;
  result: "pass" | "fail" | null; photo_sha256: string | null;
  engineer_id: string | null; inspected_at: string | null; note: string | null;
}

export interface Evaluation {
  status: DecisionStatus; reasons: string[]; amount_paise: number; retention_paise: number;
  penalty_paise: number; payout_paise: number; days_late: number;
}

export interface ReleaseResult {
  status: DecisionStatus; replayed: boolean; reasons: string[];
  release: { id: number; amount_paise: number; retention_paise: number; penalty_paise: number; payout_paise: number } | null;
}

export class ApiError extends Error {
  constructor(public status: number, public body: unknown) {
    super(`API ${status}`);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, { cache: "no-store", ...init });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, body);
  return body as T;
}

export const api = {
  projects: () => call<ProjectSummary[]>("/projects"),
  project: (id: number) => call<Project>(`/projects/${id}`),
  checks: (stageId: number) => call<Check[]>(`/stages/${stageId}/checks`),
  evaluate: (stageId: number) => call<Evaluation>(`/stages/${stageId}/evaluation`),
  inspect: (checkId: number, body: { result: "pass" | "fail"; engineer_id: string; photo_sha256: string | null; note: string }) =>
    call<{ id: number }>(`/checks/${checkId}/inspections`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
  release: (stageId: number, key: string, actor: string) =>
    call<ReleaseResult>(`/stages/${stageId}/release`, {
      method: "POST", headers: { "Idempotency-Key": key, "X-Actor": actor },
    }),
};

export const inr = (paise: number | null | undefined) =>
  paise == null ? "–" : "₹" + Math.round(paise / 100).toLocaleString("en-IN");

export const date = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "in progress";

/** SHA-256 of the photo file, computed in the browser. The API stores the hash, not the image. */
export async function sha256(file: File): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}
