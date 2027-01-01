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
  Select,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import { type Kind, KIND_LABEL, kindLabel, openAmount, useInvoices } from "./api";
import { StatusBadge } from "./StatusBadge";

const PAGE = 50;
type StatusFilter = "open" | "overdue" | "draft" | "paid" | "cancelled" | "proof";
const FILTERS: FilterOption<StatusFilter>[] = [
  { value: undefined, label: "Alle" },
  { value: "open", label: "Offen" },
  { value: "overdue", label: "Überfällig" },
  { value: "draft", label: "Entwürfe" },
  { value: "paid", label: "Bezahlt" },
  { value: "cancelled", label: "Storniert" },
];
// nur, wenn es welche gibt: die meisten Betriebe liefern nie steuerfrei
const PROOF: FilterOption<StatusFilter> = { value: "proof", label: "Nachweis fehlt" };

export function InvoiceList() {
  const canWrite = useCan("rechnungen.write");
  const navigate = useNavigate();
  const list = useListParams();
  const q = list.get("q") ?? "";
  const status = list.get("status") as StatusFilter | undefined;
  const kind = list.get("art") ?? "";
  const partyId = list.get("kunde");
  const offset = list.offset;
  const sort = list.get("sort") ?? "-date";
  const update = list.set;

  const { data, isLoading, isError, error, isFetching } = useInvoices({
    q: q || undefined,
    status,
    kind: kind || undefined,
    party_id: partyId,
    sort,
    limit: PAGE,
    offset,
  });

  const sortButton = (key: string, label: string) => (
    <button
      type="button"
      onClick={() => update({ sort: sort === key ? `-${key}` : key })}
      className="border-0 bg-transparent p-0 font-semibold tracking-[0.08em] text-muted hover:text-text"
    >
      {label} {sort === key ? "↑" : sort === `-${key}` ? "↓" : ""}
    </button>
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Rechnungen</h1>
          <p className="mt-1 mb-0 text-muted">
            {data ? `${data.total} Rechnungen · offen ${formatMoney(data.open_total)}` : "…"}
          </p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate(`/rechnungen/neu${partyId ? `?kunde=${partyId}` : ""}`)}>
            <Plus size={16} aria-hidden="true" /> Neue Rechnung
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v })}
          label="Rechnungen durchsuchen"
          placeholder="Nummer, Betreff, Bestellnummer, Kunde …"
        />
        <FilterChips label="Status" options={data?.proofs_missing || status === "proof" ? [...FILTERS, PROOF] : FILTERS} value={status} onChange={(v) => update({ status: v })} />
        <div className="w-[200px]">
          <Select aria-label="Art" value={kind} onChange={(e) => update({ art: e.target.value })}>
            <option value="">Alle Arten</option>
            {(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </Select>
        </div>
        {partyId && (
          <Button variant="ghost" onClick={() => update({ kunde: null })}>
            Filter Kunde entfernen
          </Button>
        )}
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[820px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">{sortButton("number", "NR.")}</th>
              <th className="px-3 py-2.5 font-semibold">KUNDE / BETREFF</th>
              <th className="px-3 py-2.5 font-semibold">{sortButton("date", "DATUM")}</th>
              <th className="px-3 py-2.5 font-semibold">{sortButton("due", "FÄLLIG")}</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-3 py-2.5 text-right font-semibold">{sortButton("total", "BRUTTO")}</th>
              <th className="px-4 py-2.5 text-right font-semibold">OFFEN</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-muted">
                  {q || status || kind || partyId ? "Keine Treffer." : "Noch keine Rechnungen. Lege die erste an oder rechne einen Auftrag ab."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => {
              const open = x.status === "open" || x.status === "partial" ? openAmount(x) : 0;
              return (
                <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                  <td className="px-4 py-3 font-mono text-[12.5px] text-muted">
                    {x.number ?? "–"}
                    {(x.kind !== "invoice" || x.partial) && <div className="font-sans text-[11.5px] text-faint">{kindLabel(x)}</div>}
                  </td>
                  <td className="px-3 py-3">
                    <Link to={`/rechnungen/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                      {x.party_name}
                    </Link>
                    {(x.subject || x.order_number) && (
                      <div className="text-[12px] text-faint">
                        {[x.subject, x.order_number && `Auftrag ${x.order_number}`].filter(Boolean).join(" · ")}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-3 text-muted">{formatDate(x.invoice_date)}</td>
                  <td className={`px-3 py-3 ${x.overdue ? "font-semibold text-warn-text" : "text-muted"}`}>
                    {x.status === "draft" || x.kind === "cancellation" || x.kind === "credit_note" ? "–" : formatDate(x.due_date)}
                  </td>
                  <td className="px-3 py-3">
                    <StatusBadge invoice={x} />
                  </td>
                  <td className="px-3 py-3 text-right font-semibold tabular-nums">{formatMoney(x.total_gross)}</td>
                  <td className="px-4 py-3 text-right tabular-nums text-muted">{open ? formatMoney(open) : "–"}</td>
                </tr>
              );
            })}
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
