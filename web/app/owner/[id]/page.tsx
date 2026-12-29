"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Card, ErrorNote, StatusChip } from "@/components/ui";
import { api, date, inr, type Project, type Stage } from "@/lib/api";

/** Turn the decision reasons into words a homeowner can act on. */
function plain(stage: Stage, prevHeld: boolean): string {
  if (stage.status === "released") {
    const parts = ["Inspected and paid."];
    if (stage.retention_paise) parts.push(`${inr(stage.retention_paise)} is held back until small items are fixed.`);
    if (stage.penalty_paise) parts.push(`${inr(stage.penalty_paise)} was deducted from the contractor for the delay.`);
    return parts.join(" ");
  }
  const reasons = stage.last_reasons ?? [];
  if (stage.status === "held") {
    if (reasons.some((r) => r.startsWith("previous"))) return "Waiting for the stage before it to be fixed and paid.";
    const out: string[] = [];
    if (reasons.some((r) => r.includes("failing"))) out.push("a quality check failed and is being fixed");
    if (reasons.some((r) => r.includes("without photo"))) out.push("a check was passed without a photo");
    if (reasons.some((r) => r.includes("reuse a photo"))) out.push("a photo matched one from another site, so it is being re-inspected");
    if (reasons.some((r) => r.includes("never inspected"))) out.push("some checks are not inspected yet");
    return `Payment is on hold: ${out.join("; ") || "under review"}. Your money stays in escrow.`;
  }
  return prevHeld ? "Starts after the stage before it is paid." : "Work in progress. Not paid yet.";
}

export default function OwnerPage() {
  const id = Number(useParams<{ id: string }>().id);
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.project(id).then(setProject).catch(() => setError("Couldn't load your house.")); }, [id]);
  if (!project) return <ErrorNote error={error} />;

  const s = project.stages;
  const total = s.reduce((a, x) => a + x.amount_paise, 0);
  const paid = s.reduce((a, x) => a + (x.payout_paise ?? 0), 0);
  const retained = s.reduce((a, x) => a + (x.retention_paise ?? 0), 0);
  const penalty = s.reduce((a, x) => a + (x.penalty_paise ?? 0), 0);
  const inEscrow = total - paid - retained - penalty;

  return (
    <div>
      <Link href="/" className="text-sm text-blue-700">← Houses</Link>
      <h1 className="mt-2 text-2xl font-bold tracking-tight">Your home · {project.name}</h1>
      <p className="text-slate-600">{project.city} · built by {project.contractor}</p>

      <div className="mt-5 grid gap-3 sm:grid-cols-4">
        {[["Contract value", inr(total)], ["Paid to contractor", inr(paid)], ["Still in escrow", inr(inEscrow)],
          ["Held back + penalties", inr(retained + penalty)]].map(([k, v]) => (
          <Card key={k}><p className="text-xs text-slate-500">{k}</p><p className="mt-1 text-xl font-bold">{v}</p></Card>
        ))}
      </div>

      <ol className="mt-6 space-y-3">
        {s.map((st, i) => (
          <li key={st.id}>
            <Card className={st.status === "held" ? "border-red-200" : ""}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold">{st.seq}. {st.name}</p>
                <div className="flex items-center gap-3">
                  <span className="text-sm text-slate-600">{inr(st.amount_paise)}</span>
                  <StatusChip status={st.status === "released" ? (st.last_decision ?? "released") : st.status} />
                </div>
              </div>
              <p className="mt-1 text-sm text-slate-600">{plain(st, i > 0 && s[i - 1].status !== "released")}</p>
              <p className="mt-1 text-xs text-slate-400">Planned finish {date(st.planned_end)} · actual {date(st.actual_end)}</p>
            </Card>
          </li>
        ))}
      </ol>
      <p className="mt-6 text-xs text-slate-500">
        Every payment is recorded in a tamper-evident ledger ({project.ledger.entries} entries,{" "}
        {project.ledger.ok ? "verified" : "verification failed"}).
      </p>
    </div>
  );
}
