import type { ReactNode } from "react";

import { formatMinutes } from "./time";

export type MinuteRow = { id?: string | null; name: string; minutes: number; to?: ReactNode };

/** Stunden als Balken, der größte Wert füllt die Breite. */
export function MinuteBars({ label, rows }: { label: string; rows: MinuteRow[] }) {
  const max = Math.max(...rows.map((r) => r.minutes), 1);
  return (
    <ul aria-label={label} className="m-0 flex list-none flex-col gap-2 p-0 text-[13px]">
      {rows.map((r) => (
        <li key={r.id ?? r.name}>
          <div className="flex justify-between gap-3">
            <span className="min-w-0 truncate">{r.to ?? r.name}</span>
            <span className="shrink-0 tabular-nums">{formatMinutes(r.minutes)}</span>
          </div>
          <div aria-hidden="true" className="mt-1 h-[5px] bg-line">
            <div className="h-full bg-accent" style={{ width: `${(r.minutes / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}
