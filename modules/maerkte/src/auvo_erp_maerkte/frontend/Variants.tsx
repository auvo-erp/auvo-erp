import { useState } from "react";

import { Button, formatMoney, formatNumber, fromInput, Input, toInput } from "@auvo/core";

import { type AssortmentRow, errorText, saveQuantities, useMarketMutation, type VariantHit } from "./api";

export type Choice = { name: string; variants: VariantHit[] };

/** Mengen aller Varianten eines Artikels auf einmal eintragen; leer heißt: kommt nicht mit. */
export function VariantQuantities({
  marketId,
  choice,
  rows,
  onError,
  onClose,
}: {
  marketId: string;
  choice: Choice;
  rows: AssortmentRow[];
  onError: (message: string | null) => void;
  onClose: () => void;
}) {
  const present = new Map(rows.map((r) => [r.item_id, r.quantity]));
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(choice.variants.map((v) => [v.id, toInput(present.get(v.id) ?? null)])),
  );
  const save = useMarketMutation(saveQuantities);

  async function submit() {
    onError(null);
    const items = [];
    for (const v of choice.variants) {
      const text = (values[v.id] ?? "").trim();
      const quantity = text ? fromInput(text) : null;
      if (text && !(Number(quantity) > 0)) {
        onError(`${choice.name}, ${v.label}: Bitte eine Menge über 0 eingeben oder das Feld leeren.`);
        return;
      }
      if (quantity !== null || present.has(v.id)) items.push({ item_id: v.id, quantity });
    }
    try {
      if (items.length) await save.mutateAsync({ id: marketId, items });
      onClose();
    } catch (err) {
      onError(errorText(err));
    }
  }

  return (
    <form
      aria-label={`Mengen ${choice.name}`}
      className="flex flex-col gap-3 border border-line p-3"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <div>
        <b>{choice.name}</b>
        <div className="text-[12.5px] text-muted">Wie viele kommen von jeder Variante mit? Leer lassen, was nicht mitkommt.</div>
      </div>
      <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-x-6 gap-y-2 p-0">
        {choice.variants.map((v) => (
          <li key={v.id} className="flex items-center justify-between gap-3">
            <span>
              {v.label}
              <span className="block text-[12px] text-muted">
                {formatMoney(v.price_gross)}
                {v.stock !== null && ` · Bestand ${formatNumber(v.stock)}`}
              </span>
            </span>
            <span className="w-20">
              <Input
                inputMode="decimal"
                aria-label={`Menge ${v.label}`}
                value={values[v.id]}
                onChange={(e) => setValues({ ...values, [v.id]: e.target.value })}
              />
            </span>
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Mengen speichern
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
