import { ClipboardList, Plus } from "lucide-react";

import {
  Button,
  Card,
  FilterChips,
  type FilterOption,
  formatDate,
  formatMoney,
  Link,
  Pagination,
  SearchBar,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import { useModule, useOrders } from "./api";
import { StatusBadge } from "./StatusBadge";

const PAGE = 50;
const FILTERS: FilterOption<string>[] = [
  { value: undefined, label: "Alle" },
  { value: "draft", label: "Entwürfe" },
  { value: "open", label: "Offen" },
  { value: "overdue", label: "Überfällig" },
  { value: "received", label: "Geliefert" },
  { value: "cancelled", label: "Storniert" },
];

export function OrderList() {
  const canWrite = useCan("bestellungen.write");
  const stock = useModule("lager");
  const navigate = useNavigate();
  const list = useListParams();
  const q = list.get("q") ?? "";
  const status = list.get("status");
  const partyId = list.get("lieferant");
  const { data, isLoading, error } = useOrders({ q: q || undefined, status, party_id: partyId, limit: PAGE, offset: list.offset });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Bestellungen</h1>
          <p className="mt-1 mb-0 text-muted">{data ? `${data.total} Bestellungen bei Lieferanten` : "…"}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {stock && (
            <Button onClick={() => navigate("/bestellungen/bedarf")}>
              <ClipboardList size={16} aria-hidden="true" /> Bedarf
            </Button>
          )}
          {canWrite && (
            <Button variant="primary" onClick={() => navigate(`/bestellungen/neu${partyId ? `?lieferant=${partyId}` : ""}`)}>
              <Plus size={16} aria-hidden="true" /> Neue Bestellung
            </Button>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar value={q} onSearch={(v) => list.set({ q: v })} label="Bestellungen durchsuchen" placeholder="Nummer, Lieferant, Artikel, Auftrag …" />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => list.set({ status: v })} />
        {partyId && (
          <Button variant="ghost" onClick={() => list.set({ lieferant: null })}>
            Filter Lieferant entfernen
          </Button>
        )}
      </div>
      <Card className="overflow-x-auto p-0">
        {error && <p className="m-5 text-warn-text">{error.message}</p>}
        {isLoading && <p className="m-5 text-muted">Lädt …</p>}
        {data?.items.length === 0 && (
          <p className="m-5 text-muted">{q || status || partyId ? "Keine Treffer." : "Noch keine Bestellungen."}</p>
        )}
        {!!data?.items.length && (
          <table className="w-full min-w-[720px] border-collapse text-[13px]">
            <thead>
              <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="px-4 py-2.5 font-semibold">NR.</th>
                <th className="px-3 py-2.5 font-semibold">LIEFERANT</th>
                <th className="px-3 py-2.5 font-semibold">DATUM</th>
                <th className="px-3 py-2.5 font-semibold">LIEFERTERMIN</th>
                <th className="px-3 py-2.5 font-semibold">STATUS</th>
                <th className="px-4 py-2.5 text-right font-semibold">BETRAG NETTO</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((x) => (
                <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                  <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number ?? "–"}</td>
                  <td className="px-3 py-3">
                    <Link to={`/bestellungen/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                      {x.party_name}
                    </Link>
                    <div className="text-[12px] text-faint">
                      {[
                        x.line_count === 1 ? "1 Position" : `${x.line_count} Positionen`,
                        x.status === "partial" && `${x.open_count} offen`,
                        x.supplier_reference,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </td>
                  <td className="px-3 py-3 text-muted">{formatDate(x.order_date)}</td>
                  <td className="px-3 py-3 text-muted">{x.expected_date ? formatDate(x.expected_date) : "–"}</td>
                  <td className="px-3 py-3">
                    <StatusBadge order={x} />
                  </td>
                  <td className="px-4 py-3 text-right font-semibold tabular-nums">{formatMoney(x.total_net)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && (
          <div className="border-t border-line-soft px-4 py-2 text-[12.5px] empty:hidden">
            <Pagination offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />
          </div>
        )}
      </Card>
    </div>
  );
}
