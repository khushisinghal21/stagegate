"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { firstOpen, StageTabs } from "@/components/StageTabs";
import { Card, ErrorNote, SeverityTag, StatusChip } from "@/components/ui";
import { api, sha256, type Check, type Project } from "@/lib/api";

const ENGINEER = "eng-ravi";

export default function EngineerPage() {
  const id = Number(useParams<{ id: string }>().id);
  const [project, setProject] = useState<Project | null>(null);
  const [stageId, setStageId] = useState<number | null>(null);
  const [checks, setChecks] = useState<Check[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadProject = useCallback(async () => {
    const p = await api.project(id);
    setProject(p);
    setStageId((cur) => cur ?? firstOpen(p.stages));
  }, [id]);
  const loadChecks = useCallback(async (sid: number) => setChecks(await api.checks(sid)), []);

  useEffect(() => { loadProject().catch(() => setError("Couldn't load this house.")); }, [loadProject]);
  useEffect(() => { if (stageId) loadChecks(stageId).catch(() => setError("Couldn't load checks.")); }, [stageId, loadChecks]);

  if (!project) return <ErrorNote error={error} />;
  const stage = project.stages.find((s) => s.id === stageId);
  const done = checks.filter((c) => c.result).length;

  return (
    <div>
      <Link href="/" className="text-sm text-blue-700">← Houses</Link>
      <h1 className="mt-2 text-2xl font-bold tracking-tight">Site inspection · {project.name}</h1>
      <p className="text-slate-600">{project.city} · {project.contractor} · signed in as {ENGINEER}</p>
      <div className="mt-5"><StageTabs stages={project.stages} selected={stageId} onSelect={setStageId} /></div>
      {stage && (
        <Card className="mt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">{stage.seq}. {stage.name}</h2>
            <div className="flex items-center gap-3 text-sm text-slate-600">
              {done} of {checks.length} inspected <StatusChip status={stage.status} />
            </div>
          </div>
          {stage.status === "released" && <p className="mt-2 text-sm text-slate-500">This stage is paid. Inspections here are read-only.</p>}
          <ul className="mt-4 divide-y divide-slate-100">
            {checks.map((c) => (
              <CheckRow key={c.id} check={c} locked={stage.status === "released"}
                        onSaved={async () => { await loadChecks(stage.id); await loadProject(); }} />
            ))}
          </ul>
          <ErrorNote error={error} />
        </Card>
      )}
    </div>
  );
}

function CheckRow({ check, locked, onSaved }: { check: Check; locked: boolean; onSaved: () => Promise<void> }) {
  const [photo, setPhoto] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const severe = check.severity !== "minor";

  async function save(result: "pass" | "fail") {
    setBusy(true); setError(null);
    try {
      await api.inspect(check.id, { result, engineer_id: ENGINEER, photo_sha256: photo ? await sha256(photo) : null, note });
      setPhoto(null); setNote("");
      await onSaved();
    } catch {
      setError("Couldn't save. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <SeverityTag severity={check.severity} />
            <span className="font-medium">{check.title}</span>
            <span className="text-xs text-slate-400">{check.code}</span>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            {check.result == null ? "Not inspected yet"
              : `Last: ${check.result === "pass" ? "passed" : "failed"} by ${check.engineer_id}` +
                (check.photo_sha256 ? ` · photo ${check.photo_sha256.slice(0, 8)}…` : " · no photo") +
                (check.note ? ` · “${check.note}”` : "")}
          </p>
        </div>
        <span className={`text-sm font-semibold ${check.result === "pass" ? "text-emerald-700" : check.result === "fail" ? "text-red-700" : "text-slate-400"}`}>
          {check.result ?? "pending"}
        </span>
      </div>
      {!locked && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <label className="cursor-pointer rounded-lg border border-dashed border-slate-300 px-3 py-1.5 text-sm text-slate-600 hover:border-blue-400">
            {photo ? photo.name : severe ? "Attach photo (needed to pass)" : "Attach photo"}
            <input type="file" accept="image/*" capture="environment" className="hidden"
                   onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
          </label>
          <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)"
                 className="min-w-40 flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-sm" />
          <button disabled={busy} onClick={() => save("pass")}
                  className="rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50">Pass</button>
          <button disabled={busy} onClick={() => save("fail")}
                  className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50">Fail</button>
          {severe && !photo && check.result !== "pass" && <span className="text-xs text-amber-700">A {check.severity} pass with no photo will hold the payment.</span>}
        </div>
      )}
      <ErrorNote error={error} />
    </li>
  );
}
