"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { firstOpen, StageTabs } from "@/components/StageTabs";
import { Card, ErrorNote, StatusChip } from "@/components/ui";
import { ApiError, api, date, inr, type Evaluation, type Project, type ReleaseResult } from "@/lib/api";

const ACTOR = "pm-anita";

export default function PmPage() {
  const id = Number(useParams<{ id: string }>().id);
  const [project, setProject] = useState<Project | null>(null);
  const [stageId, setStageId] = useState<number | null>(null);
  const [preview, setPreview] = useState<Evaluation | null>(null);
  const [result, setResult] = useState<ReleaseResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per release attempt: a retry after a network error reuses it, so it can't pay twice.
  const pendingKey = useRef<string | null>(null);

  const load = useCallback(async () => {
    const p = await api.project(id);
    setProject(p);
    setStageId((cur) => cur ?? firstOpen(p.stages));
  }, [id]);

  useEffect(() => { load().catch(() => setError("Couldn't load this house.")); }, [load]);
  useEffect(() => {
    setResult(null); setError(null); pendingKey.current = null;
    if (stageId) api.evaluate(stageId).then(setPreview).catch(() => setPreview(null));
  }, [stageId]);

  async function release() {
    if (!stageId) return;
    setBusy(true); setError(null);
    pendingKey.current ??= crypto.randomUUID();
    try {
      const r = await api.release(stageId, pendingKey.current, ACTOR);
      setResult(r);
      pendingKey.current = null;
      await load();
      setPreview(await api.evaluate(stageId));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setError("This stage was already paid, so nothing was sent again.");
        pendingKey.current = null;
        await load();
      } else {
        setError("The request didn't go through. Pressing Release again is safe: it reuses the same key.");
      }
    } finally {
      setBusy(false);
    }
  }

  if (!project) return <ErrorNote error={error} />;
  const stage = project.stages.find((s) => s.id === stageId);
  const shown = result ? { status: result.status, reasons: result.reasons } : preview;

  return (
    <div>
      <Link href="/" className="text-sm text-blue-700">← Houses</Link>
      <h1 className="mt-2 text-2xl font-bold tracking-tight">Stage payments · {project.name}</h1>
      <p className="text-slate-600">{project.city} · {project.contractor} · signed in as {ACTOR}</p>
      <div className="mt-5"><StageTabs stages={project.stages} selected={stageId} onSelect={setStageId} /></div>

      {stage && (
        <div className="mt-4 grid gap-4 md:grid-cols-5">
          <Card className="md:col-span-3">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">{stage.seq}. {stage.name}</h2>
              <StatusChip status={stage.status} />
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-y-1 text-sm">
              <dt className="text-slate-500">Stage amount</dt><dd className="text-right font-medium">{inr(stage.amount_paise)}</dd>
              <dt className="text-slate-500">Planned finish</dt><dd className="text-right">{date(stage.planned_end)}</dd>
              <dt className="text-slate-500">Actual finish</dt><dd className="text-right">{date(stage.actual_end)}</dd>
              <dt className="text-slate-500">Checks</dt><dd className="text-right">{stage.checks}</dd>
            </dl>

            {shown && (
              <div className="mt-4 rounded-lg bg-slate-50 p-3">
                <p className="text-sm font-semibold">
                  {result ? (result.replayed ? "Same request seen before. Showing the first answer:" : "Decision:")
                          : stage.status === "released" ? "Paid." : "If you release now:"}{" "}
                  <StatusChip status={shown.status} />
                </p>
                {shown.reasons.length > 0 ? (
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {shown.reasons.map((r) => <li key={r}>{r}</li>)}
                  </ul>
                ) : <p className="mt-2 text-sm text-slate-600">All checks passed with photos, and it finished on time.</p>}
              </div>
            )}

            {stage.status !== "released" && (
              <button onClick={release} disabled={busy}
                      className="mt-4 w-full rounded-lg bg-blue-700 px-4 py-2.5 font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
                {busy ? "Deciding…" : `Release payment for stage ${stage.seq}`}
              </button>
            )}
            <ErrorNote error={error} />
          </Card>

          <Card className="md:col-span-2">
            <h3 className="font-semibold">Money for this stage</h3>
            {(() => {
              const m = result?.release ?? (stage.status === "released"
                ? { payout_paise: stage.payout_paise, retention_paise: stage.retention_paise, penalty_paise: stage.penalty_paise }
                : preview && preview.status !== "hold" ? preview : null);
              if (!m) return <p className="mt-2 text-sm text-slate-500">Nothing leaves escrow while the stage is held.</p>;
              return (
                <dl className="mt-3 grid grid-cols-2 gap-y-1 text-sm">
                  <dt className="text-slate-500">To contractor</dt><dd className="text-right font-semibold">{inr(m.payout_paise)}</dd>
                  <dt className="text-slate-500">Retained</dt><dd className="text-right">{inr(m.retention_paise)}</dd>
                  <dt className="text-slate-500">Delay penalty</dt><dd className="text-right">{inr(m.penalty_paise)}</dd>
                </dl>
              );
            })()}
            <p className="mt-4 text-xs text-slate-500">
              Ledger: {project.ledger.ok ? `${project.ledger.entries} entries, hash chain intact` : "hash chain broken. Check the ledger."}
            </p>
          </Card>
        </div>
      )}
    </div>
  );
}
