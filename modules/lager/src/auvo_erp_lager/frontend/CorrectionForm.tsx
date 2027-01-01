import { useState } from "react";

import { ApiError, Button, ErrorBox, Field, fromInput, http, Input, Segmented, Select } from "@auvo/core";

import { type CorrectionOut, formatQty, REASON_KINDS, REASON_LABEL, type ReasonKind, todayIso, useLagerMutation } from "./api";

/**
 * Umbuchung buchen: Zu- oder Abgang mit Grund, Notiz und Datum. Auf der Artikelseite (Tab „Lager“)
 * und unter Lager → Umbuchungen (seit 0.6). `stock`: aktueller Bestand für die Vorschau.
 */
export function CorrectionForm({
  itemId,
  stock,
  unit,
  onDone,
}: {
  itemId: string;
  stock?: string;
  unit?: string;
  onDone: () => void;
}) {
  const [direction, setDirection] = useState<"in" | "out">("out");
  const [amount, setAmount] = useState("");
  const [reasonKind, setReasonKind] = useState<ReasonKind>("loss");
  const [reason, setReason] = useState("");
  const [day, setDay] = useState(todayIso());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [warnings, setWarnings] = useState<string[]>([]);
  const value = fromInput(amount);
  const signed = value && !Number.isNaN(Number(value)) ? (direction === "out" ? `-${value}` : value) : null;
  const preview = signed && stock !== undefined ? Number(stock) + Number(signed) : null;
  const book = useLagerMutation(() =>
    http.post<CorrectionOut>("/api/lager/corrections", {
      item_id: itemId,
      quantity: signed ?? amount,
      reason_kind: reasonKind,
      reason: reason.trim() || null,
      movement_date: day,
    }),
  );

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErrors({});
    try {
      const r = await book.mutateAsync(undefined);
      if (r.warnings.length) setWarnings(r.warnings);
      else onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors({ ...err.fields, form: Object.keys(err.fields).length ? "" : err.message });
    }
  }

  if (warnings.length)
    return (
      <div role="status" className="flex flex-col gap-2 border border-warn bg-warn-bg p-4 text-warn-text">
        <strong>Gebucht, aber:</strong>
        {warnings.map((w) => (
          <span key={w}>{w}</span>
        ))}
        <div>
          <Button onClick={onDone}>OK</Button>
        </div>
      </div>
    );

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-4">
      <Segmented
        label="Richtung"
        value={direction}
        onChange={setDirection}
        options={[
          { value: "out", label: "Abgang" },
          { value: "in", label: "Zugang" },
        ]}
      />
      <div className="grid items-start gap-3 sm:grid-cols-3">
        <Field
          label="Menge"
          hint={preview !== null ? `Bestand danach: ${formatQty(preview, unit)}` : undefined}
          error={errors.quantity}
        >
          {(fid) => <Input id={fid} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}
        </Field>
        <Field label="Grund" error={errors.reason_kind}>
          {(fid) => (
            <Select id={fid} value={reasonKind} onChange={(e) => setReasonKind(e.target.value as ReasonKind)}>
              {REASON_KINDS.map((k) => (
                <option key={k} value={k}>
                  {REASON_LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Datum" error={errors.movement_date}>
          {(fid) => <Input id={fid} type="date" value={day} max={todayIso()} onChange={(e) => setDay(e.target.value)} />}
        </Field>
      </div>
      <Field label={reasonKind === "other" ? "Notiz (Pflicht bei „Sonstiges“)" : "Notiz"} error={errors.reason}>
        {(fid) => <Input id={fid} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />}
      </Field>
      {errors.form && <ErrorBox message={errors.form} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={book.isPending}>
          Buchen
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
