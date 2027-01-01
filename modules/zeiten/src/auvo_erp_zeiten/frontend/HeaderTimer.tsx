import { Square } from "lucide-react";

import { Link } from "@auvo/core";

import { clock } from "./time";
import { useElapsed, useTimerActions } from "./timer";

/** Laufende Uhr in der Kopfzeile, auf jeder Seite; ohne Uhr nichts. */
export function HeaderTimer(_props: { id: string }) {
  const { entry, stop, busy } = useTimerActions();
  const elapsed = useElapsed();
  if (!entry) return null;
  const what = entry.order_number ?? entry.party_name ?? entry.activity;
  return (
    <div className="inline-flex items-stretch border border-accent text-[13px]">
      <Link
        to="/zeiten"
        title={[entry.activity, entry.order_number, entry.party_name].filter(Boolean).join(" · ")}
        className="flex items-center gap-2 px-2.5 py-1.5 text-text no-underline hover:bg-card-hover"
      >
        <span className="font-semibold tabular-nums">{clock(elapsed)}</span>
        <span className="hidden max-w-[140px] truncate text-muted sm:block">{what}</span>
      </Link>
      <button
        type="button"
        aria-label="Stoppuhr anhalten"
        title="Stoppuhr anhalten"
        disabled={busy}
        onClick={() => void stop()}
        className="flex items-center bg-accent px-2.5 text-accent-ink disabled:opacity-60"
      >
        <Square size={14} aria-hidden="true" className="fill-current" />
      </button>
    </div>
  );
}
