import { Paperclip, Plus } from "lucide-react";

import {
  Badge,
  Button,
  Card,
  FilterChips,
  type FilterOption,
  formatDate,
  Link,
  Pagination,
  SearchBar,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import { formatQty, RECEIPT_STATUS_LABEL, type ReceiptStatus, useInvoicesActive, useReceipts } from "./api";

const PAGE = 50;
const FILTERS: FilterOption<ReceiptStatus>[] = [
  { value: undefined, label: "Alle" },
  { value: "draft", label: "Entwürfe" },
  { value: "booked", label: "Gebucht" },
  { value: "cancelled", label: "Storniert" },
];
const INVOICE_FILTERS: FilterOption<"1">[] = [
  { value: undefined, label: "Alle" },
  { value: "1", label: "Ohne Rechnung" },
];

export function StatusBadge({ status }: { status: ReceiptStatus }) {
  const tone = status === "booked" ? "good" : status === "cancelled" ? "cancelled" : "neutral";
  return <Badge tone={tone}>{RECEIPT_STATUS_LABEL[status]}</Badge>;
}

/** Wareneingänge: Entwürfe, gebuchte und stornierte, mit Suche. */
export function ReceiptList() {
  const canWrite = useCan("lager.write");
  const navigate = useNavigate();
  const list = useListParams();
  const q = list.get("q") ?? "";
  const status = list.get("status") as ReceiptStatus | undefined;
  const offset = list.offset;
  const invoicesActive = useInvoicesActive();
  const withoutInvoice = invoicesActive && list.get("ohne-rechnung") === "1";
  const columns = invoicesActive ? 6 : 5;

  const { data, isLoading, isError, error, isFetching } = useReceipts({
    q: q || undefined,
    status,
    without_invoice: withoutInvoice || undefined,
    limit: PAGE,
    offset,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Wareneingang</h1>
          <p className="mt-1 mb-0 text-muted">{data ? `${data.total} Wareneingänge` : "…"}</p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate("/lager/wareneingang/neu")}>
            <Plus size={16} aria-hidden="true" /> Wareneingang erfassen
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Wareneingänge durchsuchen"
          placeholder="Nummer, Lieferant, Lieferschein …"
        />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => list.set({ status: v })} />
        {invoicesActive && (
          <FilterChips
            label="Rechnung"
            options={INVOICE_FILTERS}
            value={withoutInvoice ? "1" : undefined}
            onChange={(v) => list.set({ "ohne-rechnung": v })}
          />
        )}
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[720px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NUMMER</th>
              <th className="px-3 py-2.5 font-semibold">LIEFERANT / LIEFERSCHEIN</th>
              <th className="px-3 py-2.5 font-semibold">EINGANG</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              {invoicesActive && <th className="px-3 py-2.5 font-semibold">RECHNUNG</th>}
              <th className="px-4 py-2.5 text-right font-semibold">POSITIONEN</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={columns} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={columns} className="px-4 py-8 text-center text-muted">
                  {q || status || withoutInvoice ? "Keine Treffer." : "Noch keine Wareneingänge."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => (
              <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number ?? "–"}</td>
                <td className="px-3 py-3">
                  <Link to={`/lager/wareneingang/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {x.party_name ?? "ohne Lieferant"}
                  </Link>
                  <div className="flex items-center gap-1.5 text-[12px] text-faint">
                    {x.delivery_note && <span>Lieferschein {x.delivery_note}</span>}
                    {x.has_file && <Paperclip size={12} aria-label="Scan vorhanden" />}
                  </div>
                </td>
                <td className="px-3 py-3 text-muted">{formatDate(x.receipt_date)}</td>
                <td className="px-3 py-3">
                  <StatusBadge status={x.status} />
                </td>
                {invoicesActive && (
                  <td className="px-3 py-3">
                    {x.invoice_id ? (
                      <Link to={`/eingangsrechnungen/${x.invoice_id}`} className="font-mono text-[12.5px]">
                        {x.invoice_number}
                      </Link>
                    ) : (
                      <span className="text-faint">–</span>
                    )}
                  </td>
                )}
                <td className="px-4 py-3 text-right tabular-nums">
                  {x.line_count} <span className="text-muted">({formatQty(x.quantity)} Einheiten)</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {data && <Pagination offset={offset} limit={PAGE} total={data.total} onChange={list.setOffset} />}
    </div>
  );
}
