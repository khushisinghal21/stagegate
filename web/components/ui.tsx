import type { DecisionStatus, Severity, StageStatus } from "@/lib/api";

const STAGE: Record<StageStatus | DecisionStatus, { label: string; cls: string }> = {
  open: { label: "Not paid yet", cls: "bg-slate-100 text-slate-700 ring-slate-200" },
  held: { label: "Held", cls: "bg-red-50 text-red-700 ring-red-200" },
  hold: { label: "Held", cls: "bg-red-50 text-red-700 ring-red-200" },
  released: { label: "Paid", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  release: { label: "Paid in full", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  partial: { label: "Paid, part retained", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
};

export function StatusChip({ status }: { status: StageStatus | DecisionStatus }) {
  const s = STAGE[status];
  return <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ${s.cls}`}>{s.label}</span>;
}

const SEV: Record<Severity, string> = {
  critical: "bg-red-600 text-white",
  major: "bg-orange-100 text-orange-800",
  minor: "bg-slate-100 text-slate-600",
};

export function SeverityTag({ severity }: { severity: Severity }) {
  return <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${SEV[severity]}`}>{severity}</span>;
}

export function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <div className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm ${className}`}>{children}</div>;
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null;
  return <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>;
}
