import { Play, Plus, Square } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, FieldAction, Input, useCan } from "@auvo/core";

import { type Entry, type OrderTimes, useEntries, useOrderTimes, useSetPlan } from "./api";
import { EntryForm } from "./EntryForm";
import { EntryList } from "./EntryList";
import { MinuteBars } from "./MinuteBars";
import { ResultCard } from "./ResultCard";
import { formatMinutes, parseDuration } from "./time";
import { Clock } from "./TimerCard";
import { useTimerActions } from "./timer";

const LIMIT = 500;

/** Tab „Zeiten“ am Auftrag: Stoppuhr, Einträge, geplante Stunden, Gewinn oder Verlust. */
export function OrderTab({ id }: { id: string }) {
  const canWrite = useCan("zeiten.write");
  const times = useOrderTimes(id);
  const list = useEntries({ order_id: id, limit: LIMIT });
  const [form, setForm] = useState<Entry | "neu" | null>(null);
  const close = () => setForm(null);
  const { entry, start, stop, busy } = useTimerActions();
  const here = entry?.order_id === id;
  return (
    <>
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle title="Zeiten" sub={list.data ? `zusammen ${formatMinutes(list.data.minutes)}` : undefined} />
          {canWrite && (
            <div className="flex flex-wrap gap-2">
              {here ? (
                <Button variant="primary" disabled={busy} onClick={() => void stop()}>
                  <Square size={14} aria-hidden="true" className="fill-current" /> Anhalten
                </Button>
              ) : (
                <Button variant="primary" disabled={busy} onClick={() => void start({ order_id: id })}>
                  <Play size={15} aria-hidden="true" /> Uhr starten
                </Button>
              )}
              <Button onClick={() => setForm("neu")}>
                <Plus size={15} aria-hidden="true" /> Nachtragen
              </Button>
            </div>
          )}
        </div>
        {here && (
          <div className="mt-3 border border-accent px-3 pb-2">
            <Clock />
            <p className="m-0 text-muted">{entry.activity}</p>
          </div>
        )}
        {form && (
          <div className="mt-3 border border-line p-3">
            <EntryForm key={form === "neu" ? "neu" : form.id} entry={form === "neu" ? undefined : form} orderId={id} onDone={close} onCancel={close} />
          </div>
        )}
        <ErrorBox message={list.error?.message ?? times.error?.message} />
        <div className="mt-3">
          {list.data?.total === 0 ? (
            <p className="m-0 text-muted">Noch keine Zeiten für diesen Auftrag.</p>
          ) : (
            <EntryList entries={list.data?.entries ?? []} onEdit={setForm} hideContext="order" />
          )}
        </div>
      </Card>
      {times.data && (
        <Card className="flex flex-col gap-3">
          <CardTitle title="Geplant und gebraucht" />
          <Plan key={times.data.planned ?? 0} id={id} data={times.data} canWrite={canWrite} />
          {times.data.activities.length > 0 && <MinuteBars label="Je Tätigkeit" rows={times.data.activities} />}
        </Card>
      )}
      <ResultCard id={id} />
    </>
  );
}

function Plan({ id, data, canWrite }: { id: string; data: OrderTimes; canWrite: boolean }) {
  const initial = data.planned ? formatMinutes(data.planned).replace(" h", "") : "";
  const [text, setText] = useState(initial);
  const [error, setError] = useState<string>();
  const save = useSetPlan(id);
  const over = data.planned ? data.minutes - data.planned : 0;

  async function submit(e: FormEvent) {
    e.preventDefault();
    e.stopPropagation();
    const minutes = text.trim() ? parseDuration(text, 100_000) : null;
    if (text.trim() && minutes === null) return setError("z. B. 4, 4:30 oder 90 min");
    setError(undefined);
    try {
      await save.mutateAsync(minutes);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <>
      {canWrite && (
        <form onSubmit={submit} noValidate className="flex items-start gap-2">
          <Field label="Geplante Stunden" error={error} hint="z. B. 4 oder 4:30, leer = kein Plan" className="w-52">
            {(fid) => <Input id={fid} autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />}
          </Field>
          {text !== initial && (
            <FieldAction>
              <Button type="submit" disabled={save.isPending}>
                Speichern
              </Button>
            </FieldAction>
          )}
        </form>
      )}
      {data.planned && (
        <p className={`m-0 ${over > 0 ? "text-warn-text" : "text-muted"}`}>
          {formatMinutes(data.minutes)} von {formatMinutes(data.planned)} gebraucht
          {over > 0 ? `, ${formatMinutes(over)} mehr als geplant` : over < 0 ? `, noch ${formatMinutes(-over)}` : ""}
        </p>
      )}
    </>
  );
}
