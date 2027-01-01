import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, fromInput, Input, orNull, Textarea, toInput } from "@auvo/core";

import { type Market, type MarketInput, saveMarket, useMarketMutation } from "./api";

/** Markt anlegen oder ändern. */
export function MarketForm({ market, onDone, onCancel }: { market?: Market; onDone: (saved: Market) => void; onCancel: () => void }) {
  const [form, setForm] = useState({
    name: market?.name ?? "",
    location: market?.location ?? "",
    date_from: market?.date_from ?? "",
    date_to: market?.date_to ?? "",
    booth_fee: market?.booth_fee ? toInput(market.booth_fee) : "",
    note: market?.note ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useMarketMutation(saveMarket);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    const found: Record<string, string> = {};
    if (!form.name.trim()) found.name = "Bitte einen Namen eingeben";
    if (!form.date_from) found.date_from = "Bitte einen Tag wählen";
    const fee = fromInput(form.booth_fee);
    if (fee !== null && !(Number(fee) >= 0)) found.booth_fee = "Bitte einen Betrag eingeben, z. B. 120,00";
    setErrors(found);
    if (Object.keys(found).length) return;
    const body: MarketInput = {
      name: form.name.trim(),
      location: orNull(form.location),
      date_from: form.date_from,
      date_to: form.date_to || form.date_from,
      booth_fee: fee,
      note: orNull(form.note),
    };
    try {
      onDone(await save.mutateAsync({ id: market?.id, body }));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label={market ? "Markt ändern" : "Markt anlegen"} className="flex flex-col gap-3.5">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" error={errors.name}>
          {(id) => <Input id={id} value={form.name} onChange={(e) => set({ name: e.target.value })} />}
        </Field>
        <Field label="Ort" hint="freiwillig" error={errors.location}>
          {(id) => <Input id={id} value={form.location} onChange={(e) => set({ location: e.target.value })} />}
        </Field>
        <Field label="Erster Tag" error={errors.date_from}>
          {(id) => <Input id={id} type="date" value={form.date_from} onChange={(e) => set({ date_from: e.target.value })} />}
        </Field>
        <Field label="Letzter Tag" hint="leer: nur ein Tag" error={errors.date_to}>
          {(id) => <Input id={id} type="date" min={form.date_from} value={form.date_to} onChange={(e) => set({ date_to: e.target.value })} />}
        </Field>
        <Field label="Standgebühr (€, brutto)" hint="freiwillig, für den Gewinn des Markts" error={errors.booth_fee}>
          {(id) => <Input id={id} inputMode="decimal" value={form.booth_fee} onChange={(e) => set({ booth_fee: e.target.value })} />}
        </Field>
      </div>
      <Field label="Notiz" error={errors.note}>
        {(id) => <Textarea id={id} rows={2} value={form.note} onChange={(e) => set({ note: e.target.value })} />}
      </Field>
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          {save.isPending ? "Speichert …" : "Speichern"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
