import { Play, Square } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox } from "@auvo/core";

import { type Entry, useUpdateTimer } from "./api";
import { clock } from "./time";
import { useElapsed, useTimerActions } from "./timer";
import { NO_WORK, type Work, WorkFields, workInput, workOf } from "./WorkFields";

/** Stoppuhr auf der Seite „Zeiten“: starten, anhalten, Bezug der laufenden Uhr ändern. */
export function TimerCard() {
  const { entry, start, stop, drop, busy } = useTimerActions();
  const [work, setWork] = useState<Work>(NO_WORK);
  const [editing, setEditing] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const { activity_id, ...rest } = workInput(work);
    if (await start({ ...rest, ...(activity_id && { activity_id }) })) setWork(NO_WORK);
  }

  if (!entry)
    return (
      <Card>
        <CardTitle title="Stoppuhr" />
        <form onSubmit={submit} noValidate aria-label="Stoppuhr" className="mt-3 flex flex-col gap-3.5">
          <WorkFields value={work} onChange={setWork} emptyActivity="Zuletzt benutzte" />
          <Button type="submit" variant="primary" className="py-3" disabled={busy}>
            <Play size={15} aria-hidden="true" /> Starten
          </Button>
        </form>
      </Card>
    );
  return (
    <Card className="border-accent">
      <CardTitle title="Stoppuhr läuft" />
      <Clock />
      <EntryLabel entry={entry} />
      {editing ? (
        <TimerEdit key={entry.id} entry={entry} onDone={() => setEditing(false)} />
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" className="flex-1 py-3" disabled={busy} onClick={() => void stop()}>
            <Square size={14} aria-hidden="true" className="fill-current" /> Anhalten
          </Button>
          <Button onClick={() => setEditing(true)}>Ändern</Button>
          <Button variant="ghost" disabled={busy} onClick={() => void drop()}>
            Verwerfen
          </Button>
        </div>
      )}
    </Card>
  );
}

export function Clock() {
  const elapsed = useElapsed();
  return (
    <div role="timer" aria-label="Laufende Zeit" className="mt-2 text-[34px] leading-tight font-semibold tabular-nums">
      {clock(elapsed, true)}
    </div>
  );
}

export function EntryLabel({ entry }: { entry: Entry }) {
  const parts = [entry.activity, entry.order_number, entry.party_name, entry.note].filter(Boolean);
  return <p className="mt-1 mb-0 break-words text-muted">{parts.join(" · ")}</p>;
}

function TimerEdit({ entry, onDone }: { entry: Entry; onDone: () => void }) {
  const [work, setWork] = useState<Work>(() => workOf(entry));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useUpdateTimer();

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!work.activity) return setErrors({ activity_id: "Bitte wählen" });
    try {
      await save.mutateAsync(workInput(work));
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Laufende Uhr ändern" className="mt-3 flex flex-col gap-3.5">
      <WorkFields value={work} onChange={setWork} errors={errors} emptyActivity="Bitte wählen" />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Übernehmen
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
