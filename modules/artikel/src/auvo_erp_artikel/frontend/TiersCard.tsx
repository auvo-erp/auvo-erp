import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, FieldAction, http, Input } from "@auvo/core";

import { formatMoney, fromInput, type Item, type Tier, toInput, useArtikelMutation } from "./api";

type Row = { key: number; min_qty: string; price_gross: string };

let nextKey = 0;
const row = (t?: Tier): Row => ({
  key: nextKey++,
  min_qty: t ? toInput(t.min_qty) : "",
  price_gross: t ? toInput(t.price_gross) : "",
});

/** Staffelpreise am Grundartikel; die Menge zählt über alle Varianten. */
export function TiersCard({ item, readOnly }: { item: Item; readOnly: boolean }) {
  const [rows, setRows] = useState<Row[]>(() => item.tiers.map(row));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const save = useArtikelMutation((body: Tier[]) => http.put<Item>(`/api/artikel/items/${item.id}/tiers`, body));

  const change = (key: number, field: "min_qty" | "price_gross", value: string) => {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, [field]: value } : r)));
    setSaved(false);
  };

  async function submit() {
    setErrors({});
    setMessage(null);
    const filled = rows.filter((r) => r.min_qty.trim() || r.price_gross.trim());
    try {
      const result = await save.mutateAsync(
        filled.map((r) => ({ min_qty: fromInput(r.min_qty) ?? "", price_gross: fromInput(r.price_gross) ?? "" })),
      );
      setRows(result.tiers.map(row));
      setSaved(true);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
      // Fehler kommen je Zeile ("0.min_qty"), Zeilen der Eingabe zuordnen
      const byRow: Record<string, string> = {};
      for (const [path, msg] of Object.entries(err.fields)) {
        const [index, field] = path.split(".");
        const r = filled[Number(index)];
        if (r && field) byRow[`${r.key}.${field}`] = msg;
      }
      setErrors(byRow);
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        title="Staffelpreise"
        sub={`Grundpreis ${formatMoney(item.price_gross)}. Ab der Menge gilt der Staffelpreis; bei Varianten zählt die Menge aller Varianten zusammen, Aufpreise kommen dazu.`}
      />
      {rows.length === 0 && <p className="m-0 text-muted">Keine Staffeln.</p>}
      {rows.map((r) => (
        <div key={r.key} className="flex flex-wrap items-start gap-3">
          <Field label="Ab Menge" error={errors[`${r.key}.min_qty`]} className="w-36">
            {(id) => (
              <Input
                id={id}
                value={r.min_qty}
                onChange={(e) => change(r.key, "min_qty", e.target.value)}
                inputMode="decimal"
                disabled={readOnly}
              />
            )}
          </Field>
          <Field label="Preis brutto (€)" error={errors[`${r.key}.price_gross`]} className="w-44">
            {(id) => (
              <Input
                id={id}
                value={r.price_gross}
                onChange={(e) => change(r.key, "price_gross", e.target.value)}
                inputMode="decimal"
                disabled={readOnly}
              />
            )}
          </Field>
          {!readOnly && (
            <FieldAction>
              <Button
                variant="ghost"
                aria-label={`Staffel ab ${r.min_qty || "?"} entfernen`}
                onClick={() => {
                  setRows((rs) => rs.filter((x) => x.key !== r.key));
                  setSaved(false);
                }}
              >
                <Trash2 size={15} aria-hidden="true" />
              </Button>
            </FieldAction>
          )}
        </div>
      ))}
      <ErrorBox message={message} />
      {!readOnly && (
        <div className="flex items-center gap-3">
          <Button
            onClick={() => {
              setRows((rs) => [...rs, row()]);
              setSaved(false);
            }}
          >
            <Plus size={15} aria-hidden="true" /> Staffel
          </Button>
          <Button variant="primary" onClick={submit} disabled={save.isPending}>
            Staffeln speichern
          </Button>
          {saved && (
            <span role="status" className="text-good-text">
              Gespeichert
            </span>
          )}
        </div>
      )}
    </Card>
  );
}
