import { CheckCircle2, Download, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  Checkbox,
  DetailHeader,
  ErrorBox,
  formatDate,
  fromInput,
  http,
  Input,
  saveBlob,
  toInput,
  useCan,
  useDialog,
  useNavigate,
  useParams,
} from "@auvo/core";

import { formatQty, type Inventory, type InventoryClosed, type InventoryLine, signedQty, useInventory, useLagerMutation } from "./api";

/** Inventur zählen und abschließen; abgeschlossene mit den gebuchten Differenzen. */
export function InventoryPage() {
  const { id = "" } = useParams();
  const q = useInventory(id);
  if (q.isLoading) return <p className="text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Inventur nicht gefunden"} />;
  return <InventoryView inv={q.data} />;
}

function InventoryView({ inv }: { inv: Inventory }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const canWrite = useCan("lager.write") && inv.status === "open";
  const canClose = useCan("lager.inventory") && inv.status === "open";
  const [showExpected, setShowExpected] = useState(inv.status === "closed");
  const [onlyOpen, setOnlyOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<InventoryClosed | null>(null);
  const close = useLagerMutation(() => http.post<InventoryClosed>(`/api/lager/inventories/${inv.id}/close`));
  const discard = useLagerMutation(() => http.del(`/api/lager/inventories/${inv.id}`));
  const counted = inv.lines.filter((l) => l.counted !== null).length;
  const needle = search.trim().toLowerCase();
  const lines = inv.lines.filter(
    (l) =>
      (!onlyOpen || l.counted === null) &&
      (!needle || `${l.item_number} ${l.item_name} ${l.bin ?? ""}`.toLowerCase().includes(needle)),
  );

  async function download(kind: "csv" | "pdf") {
    setError(null);
    try {
      const blob = await http.blob(`/api/lager/inventories/${inv.id}/list.${kind}?expected=${showExpected}`);
      saveBlob(blob, `Zaehlliste-${inv.count_date}.${kind}`);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  async function finish() {
    const missing = inv.lines.length - counted;
    const text =
      missing > 0
        ? `Inventur abschließen? ${missing} Positionen sind nicht gezählt und bleiben unverändert.`
        : "Inventur abschließen? Die Differenzen werden gebucht.";
    if (!(await dialog.confirm({ title: text, confirmLabel: "Abschließen" }))) return;
    setError(null);
    try {
      setResult(await close.mutateAsync(undefined));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  async function doDiscard() {
    const ok = await dialog.confirm({
      title: "Inventur verwerfen?",
      message: "Gezählte Mengen gehen verloren, gebucht wird nichts.",
      confirmLabel: "Verwerfen",
      danger: true,
    });
    if (!ok) return;
    await discard.mutateAsync(undefined);
    navigate("/lager/inventur", { replace: true });
  }

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/lager/inventur", label: "Inventuren" }}
        title={`Inventur ${formatDate(inv.count_date)}`}
        badges={
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
            <Badge tone={inv.status === "open" ? "info" : "good"}>{inv.status === "open" ? "Offen" : "Abgeschlossen"}</Badge>
            <span>{inv.category_name ? `Warengruppe ${inv.category_name}` : "alle Artikel"}</span>
            {inv.status === "closed" && <span>abgeschlossen am {formatDate(inv.closed_at)}</span>}
            {inv.note && <span>{inv.note}</span>}
          </div>
        }
        figures={[
          { label: "Gezählt", value: `${counted} / ${inv.lines.length}`, tone: inv.status === "open" && counted === inv.lines.length ? "good" : undefined },
        ]}
        actions={
          <>
            <Button variant="ghost" onClick={() => download("pdf")}>
              <Download size={15} aria-hidden="true" /> Zählliste PDF
            </Button>
            <Button variant="ghost" onClick={() => download("csv")}>
              <Download size={15} aria-hidden="true" /> CSV
            </Button>
            {canClose && (
              <>
                <Button variant="ghost" disabled={discard.isPending} onClick={() => void doDiscard()}>
                  <Trash2 size={15} aria-hidden="true" /> Verwerfen
                </Button>
                <Button variant="primary" disabled={close.isPending || counted === 0} onClick={() => void finish()}>
                  <CheckCircle2 size={15} aria-hidden="true" /> Inventur abschließen
                </Button>
              </>
            )}
          </>
        }
      />
      {result && (
        <p role="status" className="m-0 border border-good bg-good-bg p-3 text-good-text">
          Abgeschlossen: {result.booked} Differenzen gebucht
          {result.not_counted > 0 && `, ${result.not_counted} Positionen nicht gezählt (unverändert)`}.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Input
          type="search"
          aria-label="Positionen durchsuchen"
          placeholder="Nummer, Bezeichnung, Lagerplatz …"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="max-w-[320px]"
        />
        {inv.status === "open" && <Checkbox label="Nur nicht gezählte" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />}
        <Checkbox label="Soll anzeigen" checked={showExpected} onChange={(e) => setShowExpected(e.target.checked)} />
      </div>
      {error && <ErrorBox message={error} />}

      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[680px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">LAGERPLATZ</th>
              <th className="px-3 py-2.5 font-semibold">ARTIKEL</th>
              {showExpected && <th className="px-3 py-2.5 text-right font-semibold">SOLL</th>}
              <th className="px-3 py-2.5 text-right font-semibold">GEZÄHLT</th>
              {inv.status === "closed" && <th className="px-4 py-2.5 text-right font-semibold">GEBUCHT</th>}
            </tr>
          </thead>
          <tbody>
            {lines.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-muted">
                  {onlyOpen ? "Alles gezählt." : "Keine Treffer."}
                </td>
              </tr>
            )}
            {lines.map((l) => (
              <tr key={l.id} className="border-t border-line-soft">
                <td className="px-4 py-2 text-muted">{l.bin ?? "–"}</td>
                <td className="px-3 py-2">
                  <span className="font-mono text-[12px] text-muted">{l.item_number}</span> {l.item_name}
                </td>
                {showExpected && <td className="px-3 py-2 text-right text-muted tabular-nums">{formatQty(l.expected)}</td>}
                <td className="px-3 py-2 text-right">
                  {canWrite ? <CountInput inventoryId={inv.id} line={l} /> : l.counted === null ? "–" : formatQty(l.counted)}
                </td>
                {inv.status === "closed" && (
                  <td className="px-4 py-2 text-right tabular-nums">
                    {l.booked === null ? <span className="text-faint">nicht gezählt</span> : Number(l.booked) === 0 ? "0" : signedQty(l.booked)}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

    </div>
  );
}

/** Eingabe der gezählten Menge; speichert beim Verlassen des Feldes oder mit Enter. */
function CountInput({ inventoryId, line }: { inventoryId: string; line: InventoryLine }) {
  const [value, setValue] = useState(toInput(line.counted));
  const [saved, setSaved] = useState(toInput(line.counted));
  const [error, setError] = useState<string | null>(null);
  const save = useLagerMutation((counted: string | null) =>
    http.put<Inventory>(`/api/lager/inventories/${inventoryId}/lines/${line.id}`, { counted }),
  );

  async function commit() {
    if (value === saved) return;
    setError(null);
    try {
      await save.mutateAsync(fromInput(value));
      setSaved(value);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.counted ?? err.message);
    }
  }

  return (
    <div className="ml-auto flex w-[130px] flex-col items-end gap-0.5">
      <Input
        aria-label={`Gezählt: ${line.item_number} ${line.item_name}`}
        inputMode="decimal"
        value={value}
        aria-invalid={error ? true : undefined}
        onChange={(e) => setValue(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            void commit();
          }
        }}
        className="text-right"
      />
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}
