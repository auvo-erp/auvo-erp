import { Copy, Download } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, http, Input, saveBlob } from "@auvo/core";

import { type Order, orderUrl, plainQty, shopList, useOrderMutation } from "./api";

/** Bestellen im Webshop: Liste zum Kopieren oder als CSV, danach als bestellt vermerken. */
export function ShopCard({ order, onClose }: { order: Order; onClose: () => void }) {
  const [reference, setReference] = useState(order.supplier_reference ?? "");
  const [expected, setExpected] = useState(order.expected_date ?? "");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const place = useOrderMutation((channel: "webshop" | "other") =>
    http.post<Order>(`${orderUrl(order.id)}/place`, {
      channel,
      supplier_reference: reference.trim() || null,
      expected_date: expected || null,
    }),
  );
  const missing = order.lines.filter((l) => !l.supplier_number);
  const inherited = order.lines.filter((l) => l.number_inherited);

  async function copy() {
    try {
      await navigator.clipboard.writeText(shopList(order.lines));
      setNote("Kopiert: Artikelnummer und Menge je Zeile.");
    } catch {
      setNote("Kopieren geht in diesem Browser nicht. Nimm die CSV-Datei.");
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await place.mutateAsync("webshop");
      onClose();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Im Webshop bestellen" sub="Liste in die Schnellbestellung des Webshops übernehmen, dort bestellen, danach hier vermerken." />
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Art.-Nr. Lieferant</th>
              <th className="pr-4 pb-1 text-right font-medium">Menge</th>
              <th className="pb-1 font-medium">Bezeichnung</th>
            </tr>
          </thead>
          <tbody>
            {order.lines.map((l) => (
              <tr key={l.id} className="border-t border-line-soft">
                <td className="py-1.5 pr-3 font-mono text-[12.5px]">{l.supplier_number ?? <span className="text-warn-text">fehlt</span>}</td>
                <td className="py-1.5 pr-4 text-right tabular-nums">{plainQty(l.quantity)}</td>
                <td className="py-1.5">{l.name}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {missing.length > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          {missing.length === 1 ? "1 Position fehlt" : `${missing.length} Positionen fehlen`} beim Kopieren, weil die Nummer des Lieferanten nicht eingetragen ist. Trägst du sie
          an der Position ein, merkt sich das ERP die Nummer.
        </p>
      )}
      {inherited.length > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          Bei {inherited.length === 1 ? "1 Position" : `${inherited.length} Positionen`} gilt die Nummer für alle Varianten: Größe und Farbe im Webshop wählen.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" onClick={() => void copy()} disabled={missing.length === order.lines.length}>
          <Copy size={15} aria-hidden="true" /> Liste kopieren
        </Button>
        <Button type="button" onClick={async () => saveBlob(await http.blob(`${orderUrl(order.id)}/csv`), `Bestellung_${order.number ?? "Entwurf"}.csv`)}>
          <Download size={15} aria-hidden="true" /> CSV
        </Button>
        {note && (
          <span role="status" className="text-[12.5px] text-muted">
            {note}
          </span>
        )}
      </div>
      <form onSubmit={submit} className="flex flex-col gap-3 border-t border-line-soft pt-3">
        <div className="grid items-start gap-3 md:grid-cols-2">
          <Field label="Bestellnummer aus dem Webshop" hint="optional, hilft beim Zuordnen von Lieferschein und Rechnung">
            {(id) => <Input id={id} value={reference} maxLength={60} onChange={(e) => setReference(e.target.value)} />}
          </Field>
          <Field label="Liefertermin" hint="optional; danach gilt die Lieferung als überfällig">
            {(id) => <Input id={id} type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />}
          </Field>
        </div>
        <ErrorBox message={error} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={place.isPending}>
            Als bestellt vermerken
          </Button>
          <Button type="button" variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}
