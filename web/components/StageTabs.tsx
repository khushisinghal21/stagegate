"use client";

import type { Stage } from "@/lib/api";

const DOT: Record<Stage["status"], string> = { open: "bg-slate-300", held: "bg-red-500", released: "bg-emerald-500" };

export function StageTabs({ stages, selected, onSelect }: { stages: Stage[]; selected: number | null; onSelect: (id: number) => void }) {
  return (
    <div className="flex gap-2 overflow-x-auto pb-1">
      {stages.map((s) => (
        <button key={s.id} onClick={() => onSelect(s.id)}
                className={`flex shrink-0 items-center gap-2 rounded-lg border px-3 py-2 text-sm ${
                  selected === s.id ? "border-blue-600 bg-blue-50 font-semibold text-blue-800" : "border-slate-200 bg-white hover:border-slate-300"}`}>
          <span className={`h-2 w-2 rounded-full ${DOT[s.status]}`} />
          {s.seq}. {s.name}
        </button>
      ))}
    </div>
  );
}

/** The first stage that isn't paid yet, so each screen opens where the work is. */
export function firstOpen(stages: Stage[]): number | null {
  return (stages.find((s) => s.status !== "released") ?? stages[stages.length - 1])?.id ?? null;
}
