import { useState } from "react";

import { ApiError, Button, ErrorBox, Field, fromInput, Input, orNull, Select } from "@auvo/core";

import { type Detail, useCreateEntry } from "./api";

/** Wert von Hand, z. B. private Entnahme oder Rechnung aus dem Ausland (§ 13b). */
export function EntryForm({ year, data, onDone }: { year: number; data: Detail; onDone: () => void }) {
  const create = useCreateEntry();
  const [number, setNumber] = useState("");
  const [base, setBase] = useState("");
  const [tax, setTax] = useState("");
  const [note, setNote] = useState("");
  const fields = create.error instanceof ApiError ? create.error.fields : {};
  const lines = data.lines.filter((l) => !l.total && l.tax_kz !== "39");
  const line = lines.find((l) => String(l.number) === number);
  const amount = (v: string) => (v.trim() ? (fromInput(v) ?? v) : null);
  // Rechnungen aus dem Ausland: fast immer 19 %
  const suggested = line && [30, 32].includes(line.number) && Number(amount(base)) > 0;
  return (
    <form
      className="mt-3 flex flex-col gap-3 border border-line p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!line) return;
        create.mutate(
          {
            year,
            period: data.period.number,
            line: line.number,
            base: line.base_kz ? amount(base) : null,
            tax: line.tax_kz ? amount(tax) : null,
            note: orNull(note) ?? "",
          },
          { onSuccess: onDone },
        );
      }}
    >
      <Field label="Zeile" error={fields.line}>
        {(id) => (
          <Select id={id} value={number} onChange={(e) => setNumber(e.target.value)}>
            <option value="">Bitte wählen …</option>
            {lines.map((l) => (
              <option key={l.number} value={l.number}>
                {l.number}: {l.label}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <div className="grid items-start gap-3 md:grid-cols-[1fr_1fr_2fr]">
        {(!line || line.base_kz) && (
          <Field label="Betrag ohne Steuer (€)" error={fields.base}>
            {(id) => <Input id={id} value={base} inputMode="decimal" onChange={(e) => setBase(e.target.value)} />}
          </Field>
        )}
        {line?.tax_kz && (
          <Field label="Steuer (€)" error={fields.tax}>
            {(id) => <Input id={id} value={tax} inputMode="decimal" onChange={(e) => setTax(e.target.value)} />}
          </Field>
        )}
        <Field label="Notiz" error={fields.note} hint="Wofür, z. B. Rechnungsnummer">
          {(id) => <Input id={id} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </div>
      {suggested && (
        <div>
          <Button onClick={() => setTax((Number(amount(base)) * 0.19).toFixed(2).replace(".", ","))}>19 % Steuer ausrechnen</Button>
        </div>
      )}
      {create.error && Object.keys(fields).length === 0 && <ErrorBox message={create.error.message} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={create.isPending || !line || !note.trim()}>
          Speichern
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
