import { Card, ErrorBox, formatDate, formatMoney, Link, useMe } from "@auvo/core";

import { formatQty, type ReorderRow, useOrdersActive, useReorder } from "./api";

type Group = { key: string; party_id: string | null; name: string; rows: ReorderRow[] };

/** Nach Lieferant gruppieren (erster Lieferant des Artikels = zuletzt gekauft). */
export function groupBySupplier(rows: ReorderRow[]): Group[] {
  const groups = new Map<string, Group>();
  for (const r of rows) {
    const s = r.suppliers[0];
    const key = s?.party_id ?? "";
    const g = groups.get(key) ?? { key, party_id: s?.party_id ?? null, name: s?.party_name ?? "Ohne Lieferant", rows: [] };
    g.rows.push(r);
    groups.set(key, g);
  }
  return [...groups.values()].sort((a, b) => (a.party_id === null ? 1 : b.party_id === null ? -1 : a.name.localeCompare(b.name, "de")));
}

/** Artikel unter Mindestbestand, nach Lieferant, mit Fehlmenge und letztem Einkaufspreis. */
export function Reorder() {
  const q = useReorder();
  const orders = useOrdersActive();
  const purchasing = useMe().data?.modules.includes("bestellungen") ?? false; // Modul Bestellungen (seit 0.72)
  const groups = q.data ? groupBySupplier(q.data) : [];
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Bestellvorschlag</h1>
        <p className="mt-1 mb-0 text-muted">
          Geführte Artikel unter Mindestbestand oder mit mehr Reservierungen als Bestand, gruppiert nach dem Lieferanten, bei dem zuletzt gekauft wurde.{" "}
          {orders
            ? "Gemessen am verfügbaren Bestand (Bestand − für offene Aufträge reserviert). Fehlmenge = Mindestbestand − verfügbar."
            : "Fehlmenge = Mindestbestand − Bestand."}
          {purchasing && " Schon Bestelltes ist abgezogen."}
        </p>
        {purchasing && (
          <p className="mt-2 mb-0">
            <Link to="/bestellungen/bedarf">Daraus Bestellungen machen</Link>
          </p>
        )}
      </div>
      {q.isLoading && <p className="text-muted">Lädt …</p>}
      {q.error && <ErrorBox message={q.error.message} />}
      {q.data?.length === 0 && (
        <Card>
          <p className="m-0 text-muted">Es fehlt nichts.</p>
        </Card>
      )}
      {groups.map((g) => (
        <Card key={g.key} className="flex flex-col gap-2 overflow-x-auto">
          <h2 className="m-0 text-[15px] font-semibold">
            {g.party_id ? <Link to={`/kunden/${g.party_id}`}>{g.name}</Link> : g.name}
          </h2>
          <table className="w-full min-w-[640px] text-left text-[13px]">
            <thead className="text-[12px] text-muted">
              <tr>
                <th className="pb-1 font-medium">Artikel</th>
                <th className="pb-1 font-medium">Art.-Nr. Lieferant</th>
                <th className="pb-1 text-right font-medium">Bestand</th>
                {orders && <th className="pb-1 text-right font-medium">Reserviert</th>}
                <th className="pb-1 text-right font-medium">Mindestens</th>
                {purchasing && <th className="pb-1 text-right font-medium">Bestellt</th>}
                <th className="pb-1 text-right font-medium">Fehlmenge</th>
                <th className="pb-1 text-right font-medium">Letzter Preis netto</th>
              </tr>
            </thead>
            <tbody>
              {g.rows.map((r) => {
                const s = r.suppliers[0];
                return (
                  <tr key={r.item_id} className="border-t border-line-soft">
                    <td className="py-1.5 pr-3">
                      <Link to={`/artikel/${r.item_id}`}>
                        <span className="font-mono text-[12px] text-muted">{r.number}</span> {r.name}
                      </Link>
                      {r.suppliers.length > 1 && (
                        <div className="text-[12px] text-faint">auch bei {r.suppliers.slice(1).map((x) => x.party_name).join(", ")}</div>
                      )}
                    </td>
                    <td className="py-1.5 pr-3 text-muted">{s?.supplier_number ?? "–"}</td>
                    <td className={`py-1.5 pr-3 text-right tabular-nums ${Number(r.stock) < 0 ? "text-warn-text" : ""}`}>{formatQty(r.stock)}</td>
                    {orders && (
                      <td className="py-1.5 pr-3 text-right text-muted tabular-nums">{Number(r.reserved) ? formatQty(r.reserved) : "–"}</td>
                    )}
                    <td className="py-1.5 pr-3 text-right text-muted tabular-nums">{formatQty(r.min_stock)}</td>
                    {purchasing && (
                      <td className="py-1.5 pr-3 text-right text-muted tabular-nums">{Number(r.on_order) ? formatQty(r.on_order) : "–"}</td>
                    )}
                    <td className="py-1.5 pr-3 text-right font-semibold tabular-nums">{formatQty(r.missing, r.unit)}</td>
                    <td className="py-1.5 text-right tabular-nums">
                      {s?.last_price_net ? formatMoney(s.last_price_net) : "–"}
                      {s?.last_price_date && <div className="text-[12px] text-muted">{formatDate(s.last_price_date)}</div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      ))}
    </div>
  );
}
