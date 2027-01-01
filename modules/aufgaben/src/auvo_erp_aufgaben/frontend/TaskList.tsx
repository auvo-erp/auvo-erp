import { CalendarClock, Pencil, Repeat2, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError, Badge, ErrorBox, FilterChip, formatDate, IconButton, Input, Link, useCan, useDialog } from "@auvo/core";

import { dueText, quickDays, REPEAT_LABEL, type Task, today, useDeleteTask, useMoveTask, useSetDone } from "./api";

/**
 * Aufgaben zum Abhaken, Verschieben, Ändern und Löschen. `compact` (Dashboard): nur abhaken und
 * verschieben. `hideContext` lässt weg, was die Seite schon zeigt (Kunde bzw. Beleg).
 */
export function TaskList({
  tasks,
  onEdit,
  highlight,
  hideContext,
  compact = false,
}: {
  tasks: Task[];
  onEdit?: (t: Task) => void;
  highlight?: string;
  hideContext?: "party" | "ref";
  compact?: boolean;
}) {
  const [message, setMessage] = useState<string | null>(null);
  return (
    <>
      <ErrorBox message={message} />
      <ul className="m-0 flex list-none flex-col p-0">
        {tasks.map((t) => (
          <TaskRow
            key={t.id}
            task={t}
            onEdit={onEdit}
            onError={setMessage}
            marked={highlight === t.id}
            hideContext={hideContext}
            compact={compact}
          />
        ))}
      </ul>
    </>
  );
}

function TaskRow({
  task: t,
  onEdit,
  onError,
  marked,
  hideContext,
  compact,
}: {
  task: Task;
  onEdit?: (t: Task) => void;
  onError: (message: string | null) => void;
  marked: boolean;
  hideContext?: "party" | "ref";
  compact: boolean;
}) {
  const canWrite = useCan("aufgaben.write");
  const setDone = useSetDone();
  const move = useMoveTask();
  const remove = useDeleteTask();
  const dialog = useDialog();
  const [moving, setMoving] = useState(false);
  const now = today();
  const done = !!t.done_at;
  const late = !done && !!t.due && t.due < now;
  const busy = setDone.isPending || move.isPending || remove.isPending;

  async function run(action: () => Promise<unknown>) {
    onError(null);
    try {
      await action();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      onError(err.message);
    }
  }

  async function moveTo(due: string) {
    setMoving(false);
    if (due && due !== t.due) await run(() => move.mutateAsync({ id: t.id, due }));
  }

  async function confirmDelete() {
    const ok = await dialog.confirm({
      title: "Aufgabe löschen?",
      message: t.repeat && !done ? `„${t.title}“ wiederholt sich dann auch nicht mehr.` : `„${t.title}“ wird gelöscht.`,
      confirmLabel: "Löschen",
      danger: true,
    });
    if (ok) await run(() => remove.mutateAsync(t.id));
  }

  return (
    <li className={`border-t border-line-soft py-2.5 text-[13px] first:border-t-0 ${marked ? "bg-card-hover" : ""}`}>
      <div className="flex items-start gap-2.5">
        <label className="-m-2 flex shrink-0 cursor-pointer p-2">
          <input
            type="checkbox"
            checked={done}
            disabled={!canWrite || busy}
            aria-label={done ? `Wieder öffnen: ${t.title}` : `Erledigt: ${t.title}`}
            onChange={() => void run(() => setDone.mutateAsync({ id: t.id, done: !done }))}
            className="size-5 accent-[var(--color-accent)]"
          />
        </label>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className={`font-semibold break-words ${done ? "text-muted line-through" : ""}`}>{t.title}</span>
            {t.important && !done && <Badge tone="warn">Wichtig</Badge>}
          </div>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-muted">
            {done ? (
              <span>
                Erledigt am {formatDate(t.done_at ?? "")}
                {t.done_reason ? ` · ${t.done_reason}` : ""}
              </span>
            ) : (
              t.due && (
                <span className={late ? "font-semibold text-warn-text" : ""}>
                  {late ? "Überfällig seit " : ""}
                  {dueText(t, now)}
                </span>
              )
            )}
            {t.repeat && (
              <span className="inline-flex items-center gap-1">
                <Repeat2 size={13} aria-hidden="true" /> {REPEAT_LABEL[t.repeat]}
              </span>
            )}
            {hideContext !== "party" && t.party_id && (
              <Link to={`/kunden/${t.party_id}`} className="break-words text-blue">
                {t.party_name}
              </Link>
            )}
            {hideContext !== "ref" &&
              t.ref_label &&
              (t.ref_path ? (
                <Link to={t.ref_path} className="break-words text-blue">
                  {t.ref_label}
                </Link>
              ) : (
                <span>{t.ref_label}</span>
              ))}
          </div>
          {t.note && !compact && <p className="mt-1 mb-0 break-words whitespace-pre-wrap">{t.note}</p>}
        </div>
        {canWrite && (
          <div className="flex shrink-0">
            {!done && (
              <IconButton label={`Verschieben: ${t.title}`} onClick={() => setMoving(!moving)}>
                <CalendarClock size={16} aria-hidden="true" />
              </IconButton>
            )}
            {!compact && !done && onEdit && (
              <IconButton label={`Bearbeiten: ${t.title}`} onClick={() => onEdit(t)}>
                <Pencil size={15} aria-hidden="true" />
              </IconButton>
            )}
            {!compact && (
              <IconButton label={`Löschen: ${t.title}`} onClick={() => void confirmDelete()}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            )}
          </div>
        )}
      </div>
      {moving && <MovePanel task={t} now={now} onMove={(d) => void moveTo(d)} onClose={() => setMoving(false)} />}
    </li>
  );
}

/** Verschieben mit einem Tipp; ein anderes Datum gilt erst mit „Übernehmen“. */
function MovePanel({ task, now, onMove, onClose }: { task: Task; now: string; onMove: (day: string) => void; onClose: () => void }) {
  const [day, setDay] = useState("");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div role="group" aria-label={`Verschieben: ${task.title}`} className="mt-2 ml-7 flex flex-wrap items-center gap-1.5">
      {quickDays(now)
        .filter((q) => q.day !== task.due)
        .map((q) => (
          <FilterChip key={q.label} pressed={false} onClick={() => onMove(q.day)}>
            {q.label}
          </FilterChip>
        ))}
      <div className="w-[150px]">
        <Input type="date" aria-label="Anderes Datum" value={day} onChange={(e) => setDay(e.target.value)} />
      </div>
      {day && (
        <FilterChip pressed={false} onClick={() => onMove(day)}>
          Übernehmen
        </FilterChip>
      )}
    </div>
  );
}
