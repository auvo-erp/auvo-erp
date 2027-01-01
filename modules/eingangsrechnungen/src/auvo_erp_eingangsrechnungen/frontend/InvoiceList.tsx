import { Paperclip, Plus } from "lucide-react";

import {
  Button,
  Card,
  FilterChips,
  formatDate,
  formatMoney,
  Link,
  Pagination,
  SearchBar,
  Select,
  useCan,
  useListParams,
  useMe,
  useNavigate,
} from "@auvo/core";

import { KIND_LABEL, type Kind, openAmount, useInvoices } from "./api";
import { StatusBadge } from "./StatusBadge";

const PAGE = 50;
const FILTERS: { label: string; status?: string }[] = [
  { label: "Alle" },
  { label: "Zu zahlen", status: "open" },
  { label: "Überfällig", status: "overdue" },
  { label: "Skonto möglich", status: "skonto" },
  { label: "Entwürfe", status: "draft" },
  { label: "Bezahlt", status: "paid" },
  { label: "Kleinbelege", status: "receipt" },
  { label: "Wartet auf Kontoauszug", status: "awaiting" },
  { label: "Storniert", status: "cancelled" },
];
// nur mit dem Modul Buchhaltung
const UNASSIGNED = { label: "Nicht kontiert", status: "unassigned" };

export function InvoiceList() {
  const canWrite = useCan("eingangsrechnungen.write");
  const filters = useMe().data?.modules.includes("buchhaltung") ? [...FILTERS, UNASSIGNED] : FILTERS;
  const navigate = useNavigate();
  const list = useListParams();
  const update = list.set;
  const q = list.get("q") ?? "";
  const status = list.get("status");
  const kind = list.get("art") ?? "";
  const partyId = list.get("lieferant");
  const offset = list.offset;
  const sort = list.get("sort") ?? "-date";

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
          <h1 className="m-0 text-xl font-semibold tracking-tight">Eingangsrechnungen</h1>
          <p className="mt-1 mb-0 text-muted">
            {data ? `${data.total} Belege · zu zahlen ${formatMoney(data.open_total)}` : "…"}
          </p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate("/eingangsrechnungen/neu")}>
            <Plus size={16} aria-hidden="true" /> Beleg erfassen
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v })}
          label="Eingangsrechnungen durchsuchen"
          placeholder="Belegnummer, Lieferant, Rechnungsnummer …"
        />
        <FilterChips
          label="Status"
          options={filters.map((f) => ({ value: f.status, label: f.label }))}
          value={status}
          onChange={(v) => update({ status: v })}
        />
        <div className="w-[180px]">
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
          <Button variant="ghost" onClick={() => update({ lieferant: null })}>
            Filter Lieferant entfernen
          </Button>
        )}
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[860px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">{sortButton("number", "BELEG")}</th>
              <th className="px-3 py-2.5 font-semibold">LIEFERANT / RECHNUNG</th>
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
                  {q || status || kind || partyId ? "Keine Treffer." : "Noch keine Eingangsrechnungen. Erfasse den ersten Beleg."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => {
              const open = openAmount(x);
              const skonto = x.skonto_until && x.skonto_until >= todayIso() && Number(x.paid_amount) === 0 && open > 0;
              return (
                <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                  <td className="px-4 py-3 font-mono text-[12.5px] text-muted">
                    {x.number ?? "–"}
                    {x.kind !== "invoice" && <div className="font-sans text-[11.5px] text-faint">{KIND_LABEL[x.kind]}</div>}
                  </td>
                  <td className="px-3 py-3">
                    <Link to={`/eingangsrechnungen/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                      {x.supplier || "Lieferant fehlt"}
                    </Link>
                    <div className="flex items-center gap-1.5 text-[12px] text-faint">
                      {x.supplier_number && <span>Nr. {x.supplier_number}</span>}
                      {!x.has_file && x.status === "draft" && (
                        <span className="text-warn-text">ohne Belegdatei</span>
                      )}
                      {x.has_file && <Paperclip size={12} aria-label="Belegdatei vorhanden" />}
                    </div>
                  </td>
                  <td className="px-3 py-3 text-muted">{formatDate(x.invoice_date)}</td>
                  <td className={`px-3 py-3 ${x.overdue ? "font-semibold text-warn-text" : "text-muted"}`}>
                    {x.kind === "credit_note" ? "–" : formatDate(x.due_date)}
                    {skonto && (
                      <div className="text-[11.5px] font-normal text-good-text">
                        Skonto {formatMoney(x.skonto_amount)} bis {formatDate(x.skonto_until)}
                      </div>
                    )}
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

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}
