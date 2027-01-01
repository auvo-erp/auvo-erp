import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, FieldAction, formatMoney, IconButton, Input, toInput } from "@auvo/core";

import { type Contract, contractAmount, type PhoneInput, positive, useSaveHelper, whole } from "./api";

type Row = { name: string; monthly: string; months: string; percent: string };

const toRow = (c: Contract): Row => ({ name: c.name, monthly: toInput(c.monthly), months: String(c.months), percent: String(c.percent) });
const START: Row[] = [
  { name: "Handy", monthly: "", months: "12", percent: "" },
  { name: "Internet und Festnetz", monthly: "", months: "12", percent: "" },
];

/** Betrieblicher Anteil an privaten Verträgen für Telefon und Internet. */
export function PhoneForm({ year, saved, onDone }: { year: number; saved: PhoneInput | null; onDone: () => void }) {
  const [rows, setRows] = useState<Row[]>(() => saved?.contracts.map(toRow) ?? START);
  const [message, setMessage] = useState<string | null>(null);
  const save = useSaveHelper<PhoneInput>(year, "telefon");
  // Zeilen ohne Betrag zählen nicht
  const used = rows.filter((r) => r.monthly.trim());
  const total = used.reduce((sum, r) => sum + (contractAmount(r) ?? 0), 0);

  function set(index: number, changes: Partial<Row>) {
    setRows((old) => old.map((r, i) => (i === index ? { ...r, ...changes } : r)));
  }

  async function send(data: PhoneInput | null) {
    setMessage(null);
    try {
      await save.mutateAsync(data);
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const contracts: Contract[] = [];
    for (const r of used) {
      const [monthly, months, percent] = [positive(r.monthly), whole(r.months, 12), whole(r.percent, 100)];
      if (!r.name.trim() || !monthly || !months || !percent)
        return setMessage("Je Vertrag Bezeichnung, Betrag im Monat, Monate (1 bis 12) und betrieblichen Anteil (1 bis 100 %) angeben.");
      contracts.push({ name: r.name.trim(), monthly, months, percent });
    }
    if (!contracts.length) return setMessage("Mindestens einen Vertrag mit Betrag angeben.");
    void send({ contracts });
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Telefon und Internet" className="mt-3 flex flex-col gap-3 border border-line p-3">
      <p className="m-0 text-[13px] text-muted">
        Der Anteil muss sich begründen lassen, zum Beispiel mit einer Aufzeichnung über einen typischen Zeitraum. Rechnungen aufheben. Beträge
        brutto, solange du Kleinunternehmer bist, sonst netto.
      </p>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-2 items-start gap-3 border-t border-line-soft pt-3 md:grid-cols-[2fr_1fr_1fr_1fr_auto]">
          <Field label="Vertrag" className="col-span-2 md:col-span-1">
            {(id) => <Input id={id} value={r.name} maxLength={60} onChange={(e) => set(i, { name: e.target.value })} />}
          </Field>
          <Field label="Im Monat (€)">
            {(id) => <Input id={id} inputMode="decimal" value={r.monthly} onChange={(e) => set(i, { monthly: e.target.value })} />}
          </Field>
          <Field label="Monate">
            {(id) => <Input id={id} inputMode="numeric" value={r.months} onChange={(e) => set(i, { months: e.target.value })} />}
          </Field>
          <Field label="Anteil (%)">
            {(id) => <Input id={id} inputMode="numeric" value={r.percent} onChange={(e) => set(i, { percent: e.target.value })} />}
          </Field>
          <FieldAction>
            {rows.length > 1 && (
              <IconButton label={`${r.name || "Vertrag"} entfernen`} onClick={() => setRows((old) => old.filter((_, n) => n !== i))}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            )}
          </FieldAction>
        </div>
      ))}
      <div>
        <Button
          variant="ghost"
          disabled={rows.length >= 10}
          onClick={() => setRows((old) => [...old, { name: "", monthly: "", months: "12", percent: "" }])}
        >
          <Plus size={15} aria-hidden="true" /> Vertrag
        </Button>
      </div>
      <ErrorBox message={message} />
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <span className="mr-auto font-semibold" aria-live="polite">
          Zeile 44: {formatMoney(total)}
        </span>
        {saved && (
          <Button variant="ghost" disabled={save.isPending} onClick={() => void send(null)}>
            Aus der EÜR entfernen
          </Button>
        )}
        <Button type="submit" variant="primary" disabled={save.isPending}>
          In die EÜR übernehmen
        </Button>
      </div>
    </form>
  );
}
