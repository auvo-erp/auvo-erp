// Verkauf → Versand: alle Sendungen, dazu Pakete und Porto je Monat (seit 0.89).
import { Badge, Card, CardTitle, formatDate, formatMoney, Link, Pagination, SearchBar, useListParams } from "@auvo/core";

import { useShipments } from "./api";

const PAGE = 50;
const monthName = (month: string) =>
  new Date(`${month}-01T12:00:00`).toLocaleDateString("de-DE", { month: "long", year: "numeric" });

export function ShipmentList() {
  const list = useListParams();
  const q = list.get("q") ?? "";
  const { data, error, isFetching } = useShipments({ q: q || undefined, limit: PAGE, offset: list.offset });
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Versand</h1>
        <p className="mt-1 mb-0 text-muted">Sendungen legst du am Auftrag im Tab „Belege“ an.</p>
      </div>
      <SearchBar
        value={q}
        onSearch={(v) => list.set({ q: v })}
        label="Sendungen durchsuchen"
        placeholder="Sendungsnummer, Auftrag, Kunde …"
      />
      {!!data?.months.length && (
        <Card className="flex flex-col gap-2">
          <CardTitle title="Pakete je Monat" sub="Ohne Abholungen. Porto wie an den Sendungen eingetragen." />
          <ul className="m-0 grid list-none grid-cols-2 gap-2 p-0 md:grid-cols-4 lg:grid-cols-6">
            {data.months.map((m) => (
              <li key={m.month} className="border border-line-soft px-3 py-2">
                <div className="text-[12.5px] text-muted">{monthName(m.month)}</div>
                <div className="font-semibold tabular-nums">{m.count === 1 ? "1 Paket" : `${m.count} Pakete`}</div>
                <div className="text-[12.5px] text-muted tabular-nums">{formatMoney(m.cost)}</div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card className="overflow-x-auto p-0">
        {error && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[720px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">DATUM</th>
              <th className="px-3 py-2.5 font-semibold">KUNDE / AUFTRAG</th>
              <th className="px-3 py-2.5 font-semibold">VERSANDART</th>
              <th className="px-3 py-2.5 font-semibold">SENDUNGSNUMMER</th>
              <th className="px-4 py-2.5 text-right font-semibold">PORTO</th>
            </tr>
          </thead>
          <tbody>
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-muted">
                  {q ? "Keine Treffer." : "Noch keine Sendungen."}
                </td>
              </tr>
            )}
            {data?.items.map((s) => (
              <tr key={s.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 text-muted">{formatDate(s.shipped_on)}</td>
                <td className="px-3 py-3">
                  <Link to={`/auftraege/${s.order_id}?tab=documents`} className="font-semibold text-text no-underline hover:text-accent">
                    {s.party_name}
                  </Link>
                  <div className="text-[12px] text-faint">{s.document_number ?? s.order_number}</div>
                </td>
                <td className="px-3 py-3">
                  {s.method_name} {s.document_cancelled && <Badge tone="cancelled">Lieferschein storniert</Badge>}
                </td>
                <td className="px-3 py-3 font-mono text-[12.5px]">
                  {s.tracking_url ? (
                    <a href={s.tracking_url} target="_blank" rel="noreferrer">
                      {s.tracking_number}
                    </a>
                  ) : (
                    (s.tracking_number ?? "–")
                  )}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">{s.cost ? formatMoney(s.cost) : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && (
          <div className="border-t border-line-soft px-4 py-2 text-[12.5px] empty:hidden">
            <Pagination offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />
          </div>
        )}
      </Card>
    </div>
  );
}
