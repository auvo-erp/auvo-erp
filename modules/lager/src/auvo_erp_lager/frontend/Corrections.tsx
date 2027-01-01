import { Plus, Undo2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  ErrorBox,
  Field,
  FilterChips,
  formatDate,
  http,
  IconButton,
  Input,
  Link,
  Pagination,
  SearchBar,
  UNITS,
  useCan,
  useDialog,
  useListParams,
} from "@auvo/core";

import { CorrectionForm } from "./CorrectionForm";
import {
  type CorrectionOut,
  type CorrectionRow,
  formatQty,
  itemLink,
  REASON_KINDS,
  REASON_LABEL,
  type ReasonKind,
  signedQty,
  useCorrections,
  useLagerMutation,
  useProductSearch,
} from "./api";

const PAGE = 50;

/** Umbuchungen von Hand über alle Artikel (seit 0.6): Eigenverbrauch, Bruch/Schwund, Muster, Korrektur. */
export function Corrections() {
  const canWrite = useCan("lager.write");
  const list = useListParams();
  const q = list.get("q") ?? "";
  const reasonKind = list.get("grund") as ReasonKind | undefined;
  const dateFrom = list.get("von");
  const dateTo = list.get("bis");
  const [adding, setAdding] = useState(false);
  const { data, isLoading, isError, error } = useCorrections({
    q: q || undefined,
    reason_kind: reasonKind,
    date_from: dateFrom,
    date_to: dateTo,
    limit: PAGE,
    offset: list.offset,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Umbuchungen</h1>
          <p className="mt-1 mb-0 text-muted">
            Zu- und Abgänge von Hand, z. B. Eigenverbrauch, Bruch oder Muster. Wareneingänge, Lieferungen und Inventur
            buchen selbst.
          </p>
        </div>
        {canWrite && !adding && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={16} aria-hidden="true" /> Umbuchung erfassen
          </Button>
        )}
      </div>
      {adding && <NewCorrection onDone={() => setAdding(false)} />}

      <div className="flex flex-wrap items-start gap-3">
        <SearchBar value={q} onSearch={(v) => list.set({ q: v })} label="Artikel suchen" placeholder="Nummer, Bezeichnung, EAN …" className="min-w-[240px] flex-1" />
        <Field label="Von" className="w-[170px]">
          {(id) => <Input id={id} type="date" value={dateFrom ?? ""} onChange={(e) => list.set({ von: e.target.value })} />}
        </Field>
        <Field label="Bis" className="w-[170px]">
          {(id) => <Input id={id} type="date" value={dateTo ?? ""} onChange={(e) => list.set({ bis: e.target.value })} />}
        </Field>
      </div>
      <FilterChips
        label="Grund"
        value={reasonKind}
        onChange={(v) => list.set({ grund: v })}
        options={[{ value: undefined, label: "Alle" }, ...REASON_KINDS.map((k) => ({ value: k, label: REASON_LABEL[k] }))]}
      />

      <Card className="overflow-x-auto p-0">
        {isError && <ErrorBox message={error.message} />}
        <table className="w-full border-collapse text-[13.5px]">
          <thead>
            <tr className="bg-head text-left text-[12px] text-muted">
              <th className="px-4 py-2 font-semibold">Datum</th>
              <th className="px-4 py-2 font-semibold">Artikel</th>
              <th className="px-4 py-2 text-right font-semibold">Menge</th>
              <th className="px-4 py-2 font-semibold">Grund</th>
              <th className="px-4 py-2 font-semibold">Gebucht von</th>
              {canWrite && <th className="px-4 py-2" aria-label="Aktionen" />}
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-3 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-3 text-muted">
                  Keine Umbuchungen gefunden.
                </td>
              </tr>
            )}
            {data?.items.map((row) => <Row key={row.id} row={row} canWrite={canWrite} />)}
          </tbody>
        </table>
      </Card>
      {data && <Pagination offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />}
    </div>
  );
}

function Row({ row, canWrite }: { row: CorrectionRow; canWrite: boolean }) {
  const dialog = useDialog();
  const reverse = useLagerMutation(() => http.post<CorrectionOut>(`/api/lager/corrections/${row.id}/reverse`, {}));

  async function cancel() {
    const ok = await dialog.confirm({
      title: "Umbuchung stornieren?",
      message: `Es wird eine Gegenbuchung über ${signedQty(-Number(row.quantity))} mit heutigem Datum angelegt.`,
      confirmLabel: "Stornieren",
    });
    if (!ok) return;
    try {
      const r = await reverse.mutateAsync(undefined);
      if (r.warnings.length) await dialog.alert({ title: "Storniert, aber:", message: r.warnings.join("\n") });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      await dialog.alert({ title: "Nicht storniert", message: Object.values(err.fields)[0] ?? err.message });
    }
  }

  return (
    <tr className="border-t border-line-soft">
      <td className="px-4 py-2 whitespace-nowrap">{formatDate(row.movement_date)}</td>
      <td className="px-4 py-2">
        <Link to={itemLink(row)} className="text-text hover:text-accent">
          <span className="font-mono text-[12px] text-muted">{row.number}</span> {row.name ?? "–"}
        </Link>
      </td>
      <td
        className={`px-4 py-2 text-right font-semibold whitespace-nowrap tabular-nums ${Number(row.quantity) < 0 ? "text-warn-text" : "text-good-text"}`}
      >
        {signedQty(row.quantity)}
        {row.unit && <span className="font-normal text-muted"> {UNITS[row.unit] ?? row.unit}</span>}
      </td>
      <td className="px-4 py-2">
        <span className="inline-flex flex-wrap items-center gap-1.5">
          {REASON_LABEL[row.reason_kind]}
          {row.reverses_id && <Badge tone="cancelled">Storno</Badge>}
          {row.reversed && <Badge tone="cancelled">storniert</Badge>}
        </span>
        {row.reason && <div className="text-[12.5px] text-muted">{row.reason}</div>}
      </td>
      <td className="px-4 py-2 text-muted">{row.created_by_name ?? "–"}</td>
      {canWrite && (
        <td className="px-4 py-2 text-right">
          {!row.reverses_id && !row.reversed && (
            <IconButton label={`Umbuchung vom ${formatDate(row.movement_date)} stornieren`} onClick={cancel}>
              <Undo2 size={15} aria-hidden="true" />
            </IconButton>
          )}
        </td>
      )}
    </tr>
  );
}

/** Artikel suchen (Nummer, Bezeichnung, EAN; Scanner tippen die EAN), dann buchen. */
function NewCorrection({ onDone }: { onDone: () => void }) {
  const [q, setQ] = useState("");
  const [item, setItem] = useState<{ id: string; label: string; stock: string; unit: string } | null>(null);
  const hits = useProductSearch(q);

  if (item)
    return (
      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <strong>{item.label}</strong>
          <Button variant="ghost" onClick={() => setItem(null)}>
            Anderer Artikel
          </Button>
        </div>
        <CorrectionForm itemId={item.id} stock={item.stock} unit={item.unit} onDone={onDone} />
      </Card>
    );

  return (
    <Card className="flex flex-col gap-2">
      <div className="relative max-w-[520px]">
        <Input
          type="search"
          aria-label="Artikel für die Umbuchung"
          value={q}
          autoFocus
          onChange={(e) => setQ(e.target.value)}
          placeholder="Artikel suchen oder scannen: Nummer, Bezeichnung, EAN …"
        />
        {q.trim() && (
          <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
            {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
            {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein lagerfähiger Artikel gefunden.</li>}
            {hits.data?.map((h) => (
              <li key={h.item_id}>
                <button
                  type="button"
                  onClick={() => setItem({ id: h.item_id, label: `${h.number} ${h.name}`, stock: h.stock, unit: h.unit })}
                  className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
                >
                  <span>
                    <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.name}
                  </span>
                  <span className="text-muted tabular-nums">Bestand {formatQty(h.stock, h.unit)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </Card>
  );
}
