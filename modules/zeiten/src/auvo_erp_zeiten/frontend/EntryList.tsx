import { Pencil, Play, Trash2 } from "lucide-react";

import { ApiError, formatDate, IconButton, Link, useCan, useDialog } from "@auvo/core";

import { type Entry, useDeleteEntry } from "./api";
import { formatMinutes } from "./time";
import { useTimerActions } from "./timer";

type Day = { day: string; minutes: number; entries: Entry[] };

/** Zeiten je Tag; die Reihenfolge der Liste bleibt. */
export function byDay(entries: Entry[]): Day[] {
  const days: Day[] = [];
  for (const e of entries) {
    let last = days.at(-1);
    if (last?.day !== e.day) days.push((last = { day: e.day, minutes: 0, entries: [] }));
    last.entries.push(e);
    last.minutes += e.minutes ?? 0;
  }
  return days;
}

/** Erfasste Zeiten nach Tagen. `hideContext`: Auftrag bzw. Kunde weglassen, den die Seite schon zeigt. */
export function EntryList({
  entries,
  onEdit,
  hideContext,
}: {
  entries: Entry[];
  onEdit?: (e: Entry) => void;
  hideContext?: "order" | "party";
}) {
  const several = new Set(entries.map((e) => e.user_name)).size > 1;
  return (
    <div className="flex flex-col gap-3">
      {byDay(entries).map((d) => (
        <section key={d.day} aria-label={formatDate(d.day)}>
          <h3 className="m-0 flex justify-between text-[12.5px] font-semibold text-muted">
            <span>
              {new Date(`${d.day}T12:00:00`).toLocaleDateString("de-DE", { weekday: "short" })} {formatDate(d.day)}
            </span>
            <span className="tabular-nums">{formatMinutes(d.minutes)}</span>
          </h3>
          <ul className="m-0 mt-1 flex list-none flex-col p-0">
            {d.entries.map((e) => (
              <EntryRow key={e.id} entry={e} onEdit={onEdit} hideContext={hideContext} showUser={several} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function EntryRow({
  entry: e,
  onEdit,
  hideContext,
  showUser,
}: {
  entry: Entry;
  onEdit?: (e: Entry) => void;
  hideContext?: "order" | "party";
  showUser: boolean;
}) {
  const canWrite = useCan("zeiten.write");
  const dialog = useDialog();
  const remove = useDeleteEntry();
  const { start } = useTimerActions();
  const time = e.started_at
    ? new Date(e.started_at).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" })
    : null;

  async function del() {
    const sure = await dialog.confirm({
      title: "Zeit löschen?",
      message: `${e.activity}, ${formatMinutes(e.minutes ?? 0)} am ${formatDate(e.day)}`,
      confirmLabel: "Löschen",
      danger: true,
    });
    if (!sure) return;
    try {
      await remove.mutateAsync(e.id);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      await dialog.alert({ title: "Nicht gelöscht", message: err.message });
    }
  }

  return (
    <li className="flex items-start gap-3 border-t border-line-soft py-2">
      <span className="w-[58px] shrink-0 font-semibold tabular-nums">{formatMinutes(e.minutes ?? 0)}</span>
      <div className="min-w-0 flex-1">
        <div>
          {e.activity}
          {!hideContext && e.order_id && (
            <>
              {" · "}
              <Link to={`/auftraege/${e.order_id}`} className="font-mono text-[12.5px]">
                {e.order_number}
              </Link>
            </>
          )}
          {hideContext === "party" && e.order_number && <span className="font-mono text-[12.5px]"> · {e.order_number}</span>}
          {!hideContext && e.party_name && <span> · {e.party_name}</span>}
        </div>
        {(e.note || time || showUser) && (
          <div className="break-words text-[12px] text-muted">
            {[time && `ab ${time} Uhr`, showUser && e.user_name, e.note].filter(Boolean).join(" · ")}
          </div>
        )}
      </div>
      {canWrite && (
        <div className="flex shrink-0">
          <IconButton
            label={`Weiterarbeiten: ${e.activity}`}
            onClick={() =>
              void start({ activity_id: e.activity_id, order_id: e.order_id, party_id: e.order_id ? null : e.party_id, note: e.note })
            }
          >
            <Play size={15} aria-hidden="true" />
          </IconButton>
          {e.own && onEdit && (
            <IconButton label={`Ändern: ${e.activity}`} onClick={() => onEdit(e)}>
              <Pencil size={15} aria-hidden="true" />
            </IconButton>
          )}
          {e.own && (
            <IconButton label={`Löschen: ${e.activity}`} onClick={() => void del()}>
              <Trash2 size={15} aria-hidden="true" />
            </IconButton>
          )}
        </div>
      )}
    </li>
  );
}
