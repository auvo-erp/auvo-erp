import { Card, CardTitle, ErrorBox, formatMoney, Link, StatTile } from "@auvo/core";

import { type CostRow, formatQty, useCosts } from "./api";

const SOURCE: Record<CostRow["source"], string> = {
  invoice: "laut Rechnung",
  order: "laut Bestellung, noch keine Rechnung",
  stock: "nicht extra bestellt, letzter Einkaufspreis",
};

/** Material des Auftrags: was es kostet und was vom Auftragswert übrig bleibt. */
export function CostsCard({ id }: { id: string }) {
  const q = useCosts(id);
  if (q.isLoading) return null;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Nicht verfügbar"} />;
  const c = q.data;
  const kind = c.gross ? "brutto" : "netto";
  const unknown = c.rows.filter((r) => r.amount === null).length;
  const percent = Number(c.value) > 0 ? Math.round((Number(c.rest) / Number(c.value)) * 100) : null;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Material und was übrig bleibt"
        sub={
          c.gross
            ? "Alles brutto: Als Kleinunternehmer bekommst du die Umsatzsteuer aus dem Einkauf nicht zurück. Arbeitszeit ist nicht enthalten."
            : "Alles netto. Arbeitszeit ist nicht enthalten."
        }
      />
      <div className="grid gap-2.5 sm:grid-cols-3">
        <StatTile label="Auftragswert" value={formatMoney(c.value)} hint={kind} />
        <StatTile label="Material" value={formatMoney(c.total)} hint={c.estimated ? "teils geschätzt" : "laut Rechnung"} />
        <StatTile
          label="Bleibt übrig"
          value={formatMoney(c.rest)}
          hint={percent === null ? kind : `${percent} % vom Auftragswert`}
          tone={Number(c.rest) < 0 ? "warn" : "normal"}
        />
      </div>
      {unknown > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          {unknown === 1 ? "Bei 1 Position ist kein Preis bekannt" : `Bei ${unknown} Positionen ist kein Preis bekannt`}{unknown === 1 ? "; sie zählt" : "; sie zählen"} oben nicht mit.
        </p>
      )}
      {c.rows.length === 0 ? (
        <p className="m-0 text-muted">Für diesen Auftrag ist kein Material bestellt oder eingetragen.</p>
      ) : (
        <ul className="m-0 flex list-none flex-col p-0 text-[13px]" aria-label="Material">
          {c.rows.map((r, i) => (
            <li key={`${r.label}-${i}`} className="flex items-start justify-between gap-3 border-t border-line-soft py-2">
              <div className="min-w-0">
                {formatQty(r.quantity, r.unit)} {r.label}
                <div className="text-[12px] text-muted">
                  {SOURCE[r.source]}
                  {r.order_id && (
                    <>
                      {" · "}
                      <Link to={`/bestellungen/${r.order_id}`}>{r.order_number}</Link>
                    </>
                  )}
                </div>
              </div>
              <span className="shrink-0 tabular-nums">{r.amount === null ? <span className="text-warn-text">Preis fehlt</span> : formatMoney(r.amount)}</span>
            </li>
          ))}
          {Number(c.extras) !== 0 && (
            <li className="flex justify-between gap-3 border-t border-line-soft py-2">
              <span>Anteil an Versand und Nebenkosten</span>
              <span className="tabular-nums">{formatMoney(c.extras)}</span>
            </li>
          )}
        </ul>
      )}
    </Card>
  );
}
