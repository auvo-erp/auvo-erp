import { Play, Square } from "lucide-react";

import { Button, ErrorBox, Link, useCan, type WidgetProps } from "@auvo/core";

import { useEntries } from "./api";
import { formatMinutes, range, today } from "./time";
import { Clock, EntryLabel } from "./TimerCard";
import { useTimerActions } from "./timer";

/** Dashboard-Widget: Uhr starten und anhalten, Stunden heute und diese Woche. */
export function TimerWidget(_props: WidgetProps) {
  const canWrite = useCan("zeiten.write");
  const { entry, start, stop, busy } = useTimerActions();
  const now = today();
  const day = useEntries({ since: now, until: now, limit: 1 });
  const week = useEntries({ ...range("woche", now), limit: 1 });
  const error = day.error ?? week.error;
  if (error) return <ErrorBox message={error.message} />;
  return (
    <div className="flex flex-col gap-2.5">
      {entry && (
        <div>
          <Clock />
          <EntryLabel entry={entry} />
        </div>
      )}
      {canWrite && (
        <Button variant="primary" disabled={busy} onClick={() => void (entry ? stop() : start({}))}>
          {entry ? <Square size={14} aria-hidden="true" className="fill-current" /> : <Play size={15} aria-hidden="true" />}
          {entry ? "Anhalten" : "Uhr starten"}
        </Button>
      )}
      <p className="m-0 text-muted">
        Heute {formatMinutes(day.data?.minutes ?? 0)} · diese Woche {formatMinutes(week.data?.minutes ?? 0)}
      </p>
      <Link to="/zeiten" className="text-[12.5px] text-blue">
        Alle Zeiten
      </Link>
    </div>
  );
}
