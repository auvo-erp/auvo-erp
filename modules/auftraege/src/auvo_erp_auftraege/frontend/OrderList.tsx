import { Plus } from "lucide-react";

import {
  Button,
  Card,
  FilterChips,
  type FilterOption,
  formatDate,
  formatMoney,
  Input,
  Link,
  Pagination,
  SearchBar,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import { useOrders } from "./api";
import { StatusBadge } from "./StatusBadge";

const PAGE = 50;
type StatusFilter = "active" | "draft" | "confirmed" | "in_progress" | "done" | "uninvoiced" | "cancelled";
const FILTERS: FilterOption<StatusFilter>[] = [
  { value: undefined, label: "Alle" },
  { value: "active", label: "Offen" },
  { value: "draft", label: "Entwürfe" },
  { value: "confirmed", label: "Bestätigt" },
  { value: "in_progress", label: "In Arbeit" },
  { value: "done", label: "Erledigt" },
  { value: "uninvoiced", label: "Nicht abgerechnet" },
  { value: "cancelled", label: "Storniert" },
];

export function OrderList() {
  const canWrite = useCan("auftraege.write");
  const navigate = useNavigate();
  const list = useListParams();
  const q = list.get("q") ?? "";
  const status = list.get("status") as StatusFilter | undefined;
  const partyId = list.get("kunde");
  const offset = list.offset;
  const deliveryTo = list.get("liefer_bis") ?? "";
  const sort = list.get("sort") ?? "-date";
  const update = list.set;

  const { data, isLoading, isError, error, isFetching } = useOrders({
    q: q || undefined,
    status,
    party_id: partyId,
    delivery_to: deliveryTo || undefined,
    sort,
    limit: PAGE,
    offset,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Aufträge</h1>
          <p className="mt-1 mb-0 text-muted">{data ? `${data.total} Aufträge` : "…"}</p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate(`/auftraege/neu${partyId ? `?kunde=${partyId}` : ""}`)}>
            <Plus size={16} aria-hidden="true" /> Neuer Auftrag
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v })}
          label="Aufträge durchsuchen"
          placeholder="Nummer, Betreff, Bestellnummer, Kunde …"
        />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => update({ status: v })} />
        <label className="flex items-center gap-2 text-[12.5px] text-muted">
          Liefertermin bis
          <span className="w-[160px]">
            <Input
              type="date"
              value={deliveryTo}
              onChange={(e) => update({ liefer_bis: e.target.value || null, sort: e.target.value ? "delivery" : null })}
            />
          </span>
        </label>
        {partyId && (
          <Button variant="ghost" onClick={() => update({ kunde: null })}>
            Filter Kunde entfernen
          </Button>
        )}
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[760px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NR.</th>
              <th className="px-3 py-2.5 font-semibold">KUNDE / BETREFF</th>
              <th className="px-3 py-2.5 font-semibold">DATUM</th>
              <th className="px-3 py-2.5 font-semibold">
                <button
                  type="button"
                  onClick={() => update({ sort: sort === "delivery" ? "-delivery" : "delivery" })}
                  className="border-0 bg-transparent p-0 font-semibold tracking-[0.08em] text-muted hover:text-text"
                >
                  LIEFERTERMIN {sort === "delivery" ? "↑" : sort === "-delivery" ? "↓" : ""}
                </button>
              </th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-4 py-2.5 text-right font-semibold">BETRAG BRUTTO</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-muted">
                  {q || status || partyId || deliveryTo ? "Keine Treffer." : "Noch keine Aufträge. Lege den ersten an oder übernimm ein Angebot."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => (
              <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number ?? "–"}</td>
                <td className="px-3 py-3">
                  <Link to={`/auftraege/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {x.party_name}
                  </Link>
                  {(x.subject || x.customer_reference) && (
                    <div className="text-[12px] text-faint">
                      {[x.subject, x.customer_reference && `Bestellung ${x.customer_reference}`].filter(Boolean).join(" · ")}
                    </div>
                  )}
                </td>
                <td className="px-3 py-3 text-muted">{formatDate(x.order_date)}</td>
                <td className="px-3 py-3 text-muted">{x.delivery_date ? formatDate(x.delivery_date) : "–"}</td>
                <td className="px-3 py-3">
                  <StatusBadge order={x} />
                </td>
                <td className="px-4 py-3 text-right font-semibold tabular-nums">{formatMoney(x.total_gross)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && (
          <div className="border-t border-line-soft px-4 py-2 text-[12.5px] empty:hidden">
            <Pagination offset={offset} limit={PAGE} total={data.total} onChange={list.setOffset} />
          </div>
        )}
      </Card>
    </div>
  );
}
