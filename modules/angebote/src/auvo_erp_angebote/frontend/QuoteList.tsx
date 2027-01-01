import { Plus } from "lucide-react";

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

import { useQuotes } from "./api";
import { StatusBadge } from "./StatusBadge";

const PAGE = 50;
type StatusFilter = "draft" | "open" | "expired" | "accepted" | "declined" | "replaced";
const FILTERS: FilterOption<StatusFilter>[] = [
  { value: undefined, label: "Alle" },
  { value: "draft", label: "Entwürfe" },
  { value: "open", label: "Offen" },
  { value: "expired", label: "Abgelaufen" },
  { value: "accepted", label: "Angenommen" },
  { value: "declined", label: "Abgelehnt" },
  { value: "replaced", label: "Ersetzt" },
];

export function QuoteList() {
  const canWrite = useCan("angebote.write");
  const navigate = useNavigate();
  const list = useListParams();
  const q = list.get("q") ?? "";
  const status = list.get("status") as StatusFilter | undefined;
  const partyId = list.get("kunde");
  const offset = list.offset;
  const update = list.set;

  const { data, isLoading, isError, error, isFetching } = useQuotes({
    q: q || undefined,
    status,
    party_id: partyId,
    limit: PAGE,
    offset,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Angebote</h1>
          <p className="mt-1 mb-0 text-muted">{data ? `${data.total} Angebote` : "…"}</p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate(`/angebote/neu${partyId ? `?kunde=${partyId}` : ""}`)}>
            <Plus size={16} aria-hidden="true" /> Neues Angebot
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v })}
          label="Angebote durchsuchen"
          placeholder="Nummer, Betreff, Kunde …"
        />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => update({ status: v })} />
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
              <th className="px-3 py-2.5 font-semibold">GÜLTIG BIS</th>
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
                  {q || status || partyId ? "Keine Treffer." : "Noch keine Angebote. Lege das erste an."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => (
              <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number ?? "–"}</td>
                <td className="px-3 py-3">
                  <Link to={`/angebote/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {x.party_name}
                  </Link>
                  {x.subject && <div className="text-[12px] text-faint">{x.subject}</div>}
                </td>
                <td className="px-3 py-3 text-muted">{formatDate(x.quote_date)}</td>
                <td className="px-3 py-3 text-muted">{formatDate(x.valid_until)}</td>
                <td className="px-3 py-3">
                  <StatusBadge quote={x} />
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
