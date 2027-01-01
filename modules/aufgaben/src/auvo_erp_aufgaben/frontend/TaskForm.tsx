import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Checkbox,
  ErrorBox,
  Field,
  FilterChip,
  Input,
  orNull,
  PartyPicker,
  Select,
  Textarea,
  useCan,
} from "@auvo/core";

import { quickDays, type Repeat, REPEAT_LABEL, type Task, type TaskRef, today, useSaveTask } from "./api";

type PartyRef = { id: string; display_name: string };

/**
 * Aufgabe anlegen oder ändern. `party` ist vorbelegt; `taskRef` hängt eine neue Aufgabe an einen
 * Beleg oder eine Mail (der Kunde kommt dann vom Beleg).
 */
export function TaskForm({
  task,
  party: initialParty = null,
  taskRef,
  onDone,
  onCancel,
}: {
  task?: Task;
  party?: PartyRef | null;
  taskRef?: TaskRef;
  onDone: (saved: Task) => void;
  onCancel?: () => void;
}) {
  const [title, setTitle] = useState(task?.title ?? "");
  const [note, setNote] = useState(task?.note ?? "");
  const [due, setDue] = useState(task?.due ?? "");
  const [time, setTime] = useState(task?.due_time?.slice(0, 5) ?? "");
  const [important, setImportant] = useState(task?.important ?? false);
  const [repeat, setRepeat] = useState<Repeat | "">(task?.repeat ?? "");
  const [party, setParty] = useState<PartyRef | null>(
    task?.party_id ? { id: task.party_id, display_name: task.party_name ?? "" } : initialParty,
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useSaveTask();
  const canParties = useCan("parties.read");

  async function submit(e: FormEvent) {
    e.preventDefault();
    // steht auch in Formularen und Karten anderer Seiten
    e.stopPropagation();
    setMessage(null);
    const found: Record<string, string> = {};
    if (!title.trim()) found.title = "Was ist zu tun?";
    if (!due && (repeat || time)) found.due = repeat ? "Eine Wiederholung braucht ein Datum" : "Eine Uhrzeit braucht ein Datum";
    setErrors(found);
    if (Object.keys(found).length) return;
    try {
      const saved = await save.mutateAsync({
        id: task?.id,
        ref: taskRef,
        body: {
          title: title.trim(),
          note: orNull(note),
          due: due || null,
          due_time: time || null,
          important,
          repeat: repeat || null,
          party_id: party?.id ?? null,
        },
      });
      onDone(saved);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label={task ? "Aufgabe ändern" : "Neue Aufgabe"} className="flex flex-col gap-3.5">
      <Field label="Aufgabe" error={errors.title}>
        {(id) => (
          <Input
            id={id}
            maxLength={200}
            placeholder="z. B. „Wegen Liefertermin anrufen“"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        )}
      </Field>
      <div role="group" aria-label="Schnell wählen" className="flex flex-wrap gap-1.5">
        {quickDays(today()).map((q) => (
          <FilterChip key={q.label} pressed={due === q.day} onClick={() => setDue(due === q.day ? "" : q.day)}>
            {q.label}
          </FilterChip>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Fällig am" error={errors.due}>
          {(id) => <Input id={id} type="date" value={due} onChange={(e) => setDue(e.target.value)} />}
        </Field>
        <Field label="Uhrzeit" error={errors.due_time}>
          {(id) => <Input id={id} type="time" value={time} onChange={(e) => setTime(e.target.value)} />}
        </Field>
      </div>
      <Field label="Wiederholen">
        {(id) => (
          <Select id={id} value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat | "")}>
            <option value="">Nein</option>
            {Object.entries(REPEAT_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Notiz" error={errors.note}>
        {(id) => <Textarea id={id} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      {canParties && !taskRef && (
        <PartyPicker label="Kunde oder Lieferant" hint="freiwillig" value={party} error={errors.party_id} onChange={setParty} />
      )}
      <Checkbox label="Wichtig" checked={important} onChange={(e) => setImportant(e.target.checked)} />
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
