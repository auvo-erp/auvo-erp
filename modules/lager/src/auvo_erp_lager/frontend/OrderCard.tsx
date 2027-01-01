import { Card, CardTitle, ErrorBox, formatDate, Link } from "@auvo/core";

import { formatQty, type OrderStock, useOrderStock } from "./api";

const STATE_TEXT: Record<OrderStock["state"], (o: OrderStock) => string> = {
  reserved: () => "Reserviert. Ausgebucht wird mit jedem Lieferschein, sonst beim Abschluss.",
  partial: () => "Gelieferte Mengen sind ausgebucht, der Rest bleibt reserviert.",
  issued: (o) => `Ausgebucht am ${formatDate(o.issued_at)}. Änderungen am Auftrag gleicht das Lager sofort ab.`,
  exempt: () => "Der Lieferschein ist älter als die Lagerführung für Aufträge; dieser Auftrag wird nicht ausgebucht.",
  none: () => "Dieser Auftrag bucht nichts im Lager.",
};

/** Karte „Lager“ auf der Auftragsseite (Platz `auftraege.order`): je Artikel Bestand, verfügbar, ausgebucht. */
export function OrderCard({ id }: { id: string }) {
  const q = useOrderStock(id);
  if (q.isLoading) return null;
  if (q.error) return <ErrorBox message={q.error.message} />;
  const data = q.data;
  if (!data || data.lines.length === 0) return null;
  const reserving = data.state === "reserved" || data.state === "partial";
  return (
    <Card className="flex flex-col gap-3 overflow-x-auto">
      <CardTitle title="Lager" sub={STATE_TEXT[data.state](data)} />
      <table className="w-full min-w-[560px] text-left text-[13px]">
        <thead className="text-[12px] text-muted">
          <tr>
            <th className="pb-1 font-medium">Artikel</th>
            <th className="pb-1 text-right font-medium">Im Auftrag</th>
            <th className="pb-1 text-right font-medium">Bestand</th>
            {reserving && <th className="pb-1 text-right font-medium">Verfügbar</th>}
            <th className="pb-1 text-right font-medium">Ausgebucht</th>
          </tr>
        </thead>
        <tbody>
          {data.lines.map((l) => {
            const rest = Number(l.quantity) - Number(l.issued);
            const short = reserving && l.tracked && rest > 0 && Number(l.available) < rest;
            return (
              <tr key={l.item_id} className="border-t border-line-soft">
                <td className="py-1.5 pr-3">
                  <Link to={`/artikel/${l.item_id}`}>
                    <span className="font-mono text-[12px] text-muted">{l.number}</span> {l.name}
                  </Link>
                  {!l.tracked && <div className="text-[12px] text-faint">Bestand nicht geführt</div>}
                  {short && <div className="text-[12px] text-warn-text">reicht nicht: es fehlen {formatQty(rest - Number(l.available), l.unit)}</div>}
                </td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatQty(l.quantity, l.unit)}</td>
                <td className={`py-1.5 pr-3 text-right tabular-nums ${Number(l.stock) < 0 && l.tracked ? "text-warn-text" : ""}`}>
                  {l.tracked ? formatQty(l.stock) : "–"}
                </td>
                {reserving && (
                  <td className={`py-1.5 pr-3 text-right tabular-nums ${short ? "font-semibold text-warn-text" : ""}`}>
                    {l.tracked ? formatQty(l.available) : "–"}
                  </td>
                )}
                <td className="py-1.5 text-right tabular-nums">{Number(l.issued) ? formatQty(l.issued) : "–"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {reserving && <p className="m-0 text-[12px] text-muted">Verfügbar = Bestand − Reservierungen anderer offener Aufträge.</p>}
    </Card>
  );
}
