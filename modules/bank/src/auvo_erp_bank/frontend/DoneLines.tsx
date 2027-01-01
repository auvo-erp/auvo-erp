import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  ErrorBox,
  formatDate,
  formatMoney,
  http,
  FilterChips,
  type FilterOption,
  Link,
  Pagination,
  SearchBar,
  useCan,
  useDialog,
  useListParams,
} from "@auvo/core";

import { type Line, type LineFilter, LINES_PAGE, METHOD_LABEL, paymentLink, RESULT_LABEL, useBankMutation, useLines, useOptional } from "./api";

type Show = "all" | "in" | "out" | "unassigned";

const FILTER: Record<Show, LineFilter> = {
  all: {},
  in: { direction: "in" },
  out: { direction: "out" },
  unassigned: { unassigned: true },
};

/** Erledigte Buchungen mit ihren Zahlungen, Konto oder Gegenbuchung; Zuordnung rückgängig machen. */
export function DoneLines() {
  // Suche und Filter in der Adresse; ?zeige=unassigned (z. B. aus dem Widget „Bankbuchungen“)
  const list = useListParams();
  const q = list.get("q") ?? "";
  const wanted = list.get("zeige") as Show | undefined;
  const show: Show = wanted && wanted in FILTER ? wanted : "all";
  const { konten } = useOptional();
  const lines = useLines("done", q, FILTER[show], list.offset);
  const options: FilterOption<Show>[] = [
    { value: undefined, label: "Alle" },
    { value: "in", label: "Eingänge" },
    { value: "out", label: "Ausgänge" },
    ...(konten ? [{ value: "unassigned" as const, label: "Nicht kontiert" }] : []),
  ];
  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Erledigte Buchungen</h1>
      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Erledigte Buchungen durchsuchen"
          placeholder="Gegenseite, Verwendungszweck, Notiz …"
        />
        <FilterChips label="Anzeigen" options={options} value={show === "all" ? undefined : show} onChange={(v) => list.set({ zeige: v })} />
        {lines.data && <span className="text-muted">{lines.data.total} erledigt</span>}
      </div>
      {show === "unassigned" && (
        <p className="m-0 text-[12.5px] text-muted">
          Ohne Beleg erledigt, aber ohne Konto (z. B. vor Bank 0.4): Rückgängig machen und neu kontieren, sonst fehlen
          sie in der EÜR.
        </p>
      )}
      {lines.isError && <ErrorBox message={lines.error.message} />}
      {lines.data?.items.length === 0 && <p className="m-0 text-muted">Noch nichts erledigt.</p>}
      {lines.data && lines.data.items.length > 0 && (
        <Card className="flex flex-col">
          {lines.data.items.map((line) => (
            <DoneRow key={line.id} line={line} konten={konten} />
          ))}
        </Card>
      )}
      {lines.data && <Pagination offset={list.offset} limit={LINES_PAGE} total={lines.data.total} onChange={list.setOffset} />}
    </div>
  );
}

function DoneRow({ line, konten }: { line: Line; konten: boolean }) {
  const canImport = useCan("bank.import");
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);
  const undo = useBankMutation(() => http.post(`/api/bank/lines/${line.id}/undo`, {}));

  async function run() {
    const created = line.payments.some((p) => p.kind === "created");
    const text = created
      ? "Zuordnung rückgängig machen? Die dabei angelegten Zahlungen werden wieder entfernt."
      : line.result === "transfer"
        ? "Umbuchung rückgängig machen? Beide Buchungen sind danach wieder offen."
        : "Zuordnung rückgängig machen?";
    if (!(await dialog.confirm({ title: text, confirmLabel: "Rückgängig machen" }))) return;
    setMessage(null);
    try {
      await undo.mutateAsync(undefined);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-wrap items-start gap-3 border-t border-line-soft py-2.5 first:border-t-0 first:pt-0">
      <div className="min-w-0 flex-1">
        <div className="font-semibold">
          {formatDate(line.booking_date)} · {line.counterparty_name || "ohne Namen"}
        </div>
        <div className="break-words text-[12.5px] text-muted">{line.remittance || line.info}</div>
        <div className="text-[12.5px] text-muted">
          {line.result && RESULT_LABEL[line.result]}
          {line.account && (
            <span>
              {": "}
              <span className="font-mono">{line.account}</span> {line.account_label}
              {line.tax_rate && Number(line.tax_rate) > 0 && ` (${Number(line.tax_rate)} % Steuer)`}
            </span>
          )}
          {line.result === "other" && !line.account && konten && <span className="text-warn-text"> (ohne Konto)</span>}
          {line.transfer && ` mit ${line.transfer.account_name} vom ${formatDate(line.transfer.booking_date)}`}
          {line.note && `: ${line.note}`}
          {line.payments.map((p) => (
            <span key={p.id}>
              {" · "}
              {p.invoice_id ? (
                <Link to={paymentLink(p.module, p.invoice_id)} className="text-blue">
                  {p.invoice_number}
                </Link>
              ) : (
                "Zahlung entfernt"
              )}
              {p.amount && ` ${formatMoney(p.amount)}`}
              {p.method && ` (${METHOD_LABEL[p.method] ?? p.method})`}
            </span>
          ))}
        </div>
        <ErrorBox message={message} />
      </div>
      <div className={`tabular-nums font-semibold ${line.amount.startsWith("-") ? "" : "text-good-text"}`}>
        {formatMoney(line.amount)}
      </div>
      {canImport && (
        <Button variant="ghost" onClick={run} disabled={undo.isPending}>
          Rückgängig
        </Button>
      )}
    </div>
  );
}
