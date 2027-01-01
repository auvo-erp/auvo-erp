import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, Input } from "@auvo/core";

import { type Entry, useSaveEntry } from "./api";
import { formatMinutes, parseDuration, today } from "./time";
import { NO_WORK, type Work, WorkFields, workInput, workOf } from "./WorkFields";

function startTime(entry: Entry | undefined): string {
  if (!entry?.started_at) return "";
  return new Date(entry.started_at).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });
}

/** Zeit nachtragen oder ändern. `orderId` (am Auftrag) legt den Bezug fest. */
export function EntryForm({
  entry,
  orderId,
  onDone,
  onCancel,
}: {
  entry?: Entry;
  orderId?: string;
  onDone: (saved: Entry) => void;
  onCancel?: () => void;
}) {
  const [day, setDay] = useState(entry?.day ?? today());
  const [duration, setDuration] = useState(entry?.minutes ? formatMinutes(entry.minutes).replace(" h", "") : "");
  const [start, setStart] = useState(() => startTime(entry));
  const [work, setWork] = useState<Work>(() =>
    entry ? workOf(entry) : { ...NO_WORK, order: orderId ? { id: orderId, number: null, party_name: null } : null },
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useSaveEntry();
  const minutes = parseDuration(duration);

  async function submit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation(); // steht am Auftrag in dessen Formular
    setMessage(null);
    const found: Record<string, string> = {};
    if (minutes === null) found.minutes = "z. B. 1:30, 1,5 oder 90 min, höchstens 24 Stunden";
    if (!day) found.day = "Bitte einen Tag wählen";
    if (!work.activity) found.activity_id = "Bitte wählen";
    setErrors(found);
    if (minutes === null || Object.keys(found).length) return;
    try {
      onDone(await save.mutateAsync({ id: entry?.id, body: { ...workInput(work), day, minutes, start: start || null } }));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label={entry ? "Zeit ändern" : "Zeit nachtragen"} className="flex flex-col gap-3.5">
      <div className="grid grid-cols-2 gap-3">
        <Field label="Dauer" error={errors.minutes} hint={minutes ? `= ${formatMinutes(minutes)}` : "1:30, 1,5 oder 90 min"}>
          {(id) => <Input id={id} autoComplete="off" value={duration} onChange={(e) => setDuration(e.target.value)} />}
        </Field>
        <Field label="Beginn" hint="freiwillig" error={errors.start}>
          {(id) => <Input id={id} type="time" value={start} onChange={(e) => setStart(e.target.value)} />}
        </Field>
      </div>
      <Field label="Tag" error={errors.day}>
        {(id) => <Input id={id} type="date" max={today()} value={day} onChange={(e) => setDay(e.target.value)} />}
      </Field>
      <WorkFields value={work} onChange={setWork} errors={errors} fixedOrder={!!orderId} emptyActivity="Bitte wählen" />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" className="flex-1 py-3" disabled={save.isPending}>
          {save.isPending ? "Speichert …" : "Speichern"}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel}>
            Abbrechen
          </Button>
        )}
      </div>
    </form>
  );
}
