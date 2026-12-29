"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { api, inr, type ProjectSummary } from "@/lib/api";

const ROLES = [
  { href: "engineer", label: "Site engineer", hint: "Inspect checks and attach photos" },
  { href: "pm", label: "Project manager", hint: "Release stage payments" },
  { href: "owner", label: "Homeowner", hint: "See what was paid and why" },
] as const;

export default function Home() {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.projects().then(setProjects).catch(() => setError("Can't reach the StageGate API. Is it running on port 8000?"));
  }, []);

  return (
    <div>
      <h1 className="text-2xl font-bold tracking-tight">Houses</h1>
      <p className="mt-1 max-w-2xl text-slate-600">
        Each stage's money stays in escrow until every critical and major check passes with its own photo. Pick a
        house and a role.
      </p>
      <ErrorNote error={error} />
      <div className="mt-6 grid gap-4 md:grid-cols-3">
        {projects?.map((p) => (
          <Card key={p.id}>
            <h2 className="font-semibold">{p.name}</h2>
            <p className="text-sm text-slate-500">{p.city} · {p.contractor}</p>
            <p className="mt-3 text-sm">
              <span className="font-semibold">{p.released}</span> of {p.stages} stages paid
              {p.held > 0 && <span className="ml-2 font-semibold text-red-700">{p.held} held</span>}
            </p>
            <p className="text-sm text-slate-500">Contract value {inr(p.amount_paise)}</p>
            <div className="mt-4 grid gap-2">
              {ROLES.map((r) => (
                <Link key={r.href} href={`/${r.href}/${p.id}`}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm hover:border-blue-400 hover:bg-blue-50">
                  <span className="font-medium">{r.label}</span>
                  <span className="block text-xs text-slate-500">{r.hint}</span>
                </Link>
              ))}
            </div>
          </Card>
        ))}
        {projects?.length === 0 && <p className="text-slate-500">No houses yet. Run <code>python -m app.demo</code>.</p>}
      </div>
    </div>
  );
}
