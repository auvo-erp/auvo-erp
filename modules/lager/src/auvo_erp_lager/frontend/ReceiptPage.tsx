import { CheckCircle2, Download, Trash2, Upload, XCircle } from "lucide-react";
import { useRef, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  ErrorBox,
  Field,
  type Figure,
  formatDate,
  fromInput,
  http,
  IconButton,
  Input,
  Link,
  PartyPicker,
  saveBlob,
  Select,
  Textarea,
  toInput,
  useCan,
  useDialog,
  useMe,
  useNavigate,
  useParams,
  useUnsavedChanges,
} from "@auvo/core";

import {
  formatQty,
  invoiceLabel,
  type InvoiceStock,
  openLines,
  type Receipt,
  type ReceiptIn,
  todayIso,
  useInvoiceChoices,
  useInvoicesActive,
  useLagerMutation,
  useProductSearch,
  useReceipt,
} from "./api";
import { StatusBadge } from "./ReceiptList";

type LineRow = { key: string; item_id: string; label: string; quantity: string; note: string };
let nextKey = 0;
const newKey = () => `l${++nextKey}`;

/** Wareneingang erfassen (Entwurf), buchen, stornieren; Scan des Lieferscheins. */
export function ReceiptPage() {
  const { id } = useParams();
  const q = useReceipt(id);
  if (!id) return <Editor key="neu" existing={null} />;
  if (q.isLoading) return <p className="text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Wareneingang nicht gefunden"} />;
  if (q.data.status === "draft") return <Editor key={q.data.id} existing={q.data} />;
  return <Booked receipt={q.data} />;
}

function Editor({ existing }: { existing: Receipt | null }) {
  const canWrite = useCan("lager.write");
  const navigate = useNavigate();
  const dialog = useDialog();
  const [touched, setTouched] = useState(false);
  const { allowNext } = useUnsavedChanges(canWrite && (touched || !existing));
  const [partyId, setPartyId] = useState(existing?.party_id ?? null);
  const [partyName, setPartyName] = useState(existing?.party_name ?? "");
  const [day, setDay] = useState(existing?.receipt_date ?? todayIso());
  const [deliveryNote, setDeliveryNote] = useState(existing?.delivery_note ?? "");
  const [note, setNote] = useState(existing?.note ?? "");
  const [invoiceId, setInvoiceId] = useState(existing?.invoice_id ?? null);
  const invoicesActive = useInvoicesActive();
  const [lines, setLines] = useState<LineRow[]>(
    (existing?.lines ?? []).map((l) => ({
      key: newKey(),
      item_id: l.item_id,
      label: `${l.item_number} ${l.item_name}`,
      quantity: toInput(l.quantity),
      note: l.note ?? "",
    })),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);

  const body = (): ReceiptIn => ({
    party_id: partyId,
    receipt_date: day,
    delivery_note: deliveryNote.trim() || null,
    note: note.trim() || null,
    invoice_id: invoiceId,
    lines: lines.map((l) => ({ item_id: l.item_id, quantity: fromInput(l.quantity) ?? "", note: l.note.trim() || null })),
  });
  const save = useLagerMutation(() =>
    existing ? http.put<Receipt>(`/api/lager/receipts/${existing.id}`, body()) : http.post<Receipt>("/api/lager/receipts", body()),
  );
  const book = useLagerMutation((rid: string) => http.post<Receipt>(`/api/lager/receipts/${rid}/book`));
  const remove = useLagerMutation((rid: string) => http.del(`/api/lager/receipts/${rid}`));

  async function run(andBook: boolean) {
    setErrors({});
    setMessage(null);
    let saved: Receipt;
    try {
      saved = await save.mutateAsync(undefined);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors({ ...err.fields, form: Object.keys(err.fields).length ? "" : err.message });
      return;
    }
    if (andBook) {
      try {
        await book.mutateAsync(saved.id);
      } catch (err) {
        if (!(err instanceof ApiError)) throw err;
        // gespeichert, aber nicht gebucht: beim neuen Beleg zum Entwurf wechseln
        setTouched(false);
        if (!existing) {
          allowNext();
          navigate(`/lager/wareneingang/${saved.id}`, { replace: true });
          await dialog.alert({ title: "Als Entwurf gespeichert, nicht gebucht", message: err.message });
        } else setErrors({ ...err.fields, form: Object.keys(err.fields).length ? "" : err.message });
        return;
      }
    }
    setTouched(false);
    if (!existing || andBook) {
      allowNext();
      navigate(`/lager/wareneingang/${saved.id}`, { replace: true });
    } else setMessage("Gespeichert.");
  }

  function updateLine(key: string, changes: Partial<LineRow>) {
    setLines((rows) => rows.map((r) => (r.key === key ? { ...r, ...changes } : r)));
    setTouched(true);
  }

  async function doBook() {
    const ok = await dialog.confirm({
      title: "Wareneingang buchen?",
      message: "Die Mengen werden zugebucht, danach ist er unveränderbar.",
      confirmLabel: "Buchen",
    });
    if (ok) await run(true);
  }

  async function doDelete() {
    if (!existing) return;
    if (!(await dialog.confirm({ title: "Entwurf löschen?", confirmLabel: "Löschen", danger: true }))) return;
    await remove.mutateAsync(existing.id);
    allowNext();
    navigate("/lager/wareneingang", { replace: true });
  }

  const busy = save.isPending || book.isPending || remove.isPending;

  /** Offene Mengen der Rechnung übernehmen: vorhandene Artikel bekommen die offene Menge. */
  async function takeOver() {
    if (!invoiceId) return;
    setMessage(null);
    const stock = await http.get<InvoiceStock>(`/api/lager/invoices/${invoiceId}`);
    const open = openLines(stock);
    if (open.length === 0) {
      setMessage("Aus dieser Rechnung ist nichts mehr offen.");
      return;
    }
    setLines((rows) => {
      const next = rows.map((r) => {
        const hit = open.find((o) => o.item_id === r.item_id);
        return hit ? { ...r, quantity: toInput(hit.quantity) } : r;
      });
      for (const o of open) {
        if (!rows.some((r) => r.item_id === o.item_id))
          next.push({ key: newKey(), item_id: o.item_id, label: `${o.item_number} ${o.item_name}`, quantity: toInput(o.quantity), note: "" });
      }
      return next;
    });
    setTouched(true);
    setMessage(`${open.length} offene Positionen übernommen.`);
  }

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/lager/wareneingang", label: "Wareneingänge" }}
        title={existing ? `Wareneingang${partyName ? ` von ${partyName}` : ""}` : "Wareneingang erfassen"}
        badges={existing && <StatusBadge status="draft" />}
        figures={[{ label: "Positionen", value: String(lines.length) }]}
        actions={
          canWrite && (
            <>
              {existing && (
                <Button variant="ghost" disabled={busy} onClick={() => void doDelete()}>
                  <Trash2 size={15} aria-hidden="true" /> Löschen
                </Button>
              )}
              <Button disabled={busy || lines.length === 0} onClick={() => void doBook()}>
                <CheckCircle2 size={15} aria-hidden="true" /> Speichern und buchen
              </Button>
            </>
          )
        }
        dirty={canWrite && (touched || !existing)}
        saving={save.isPending}
        onSave={canWrite ? () => void run(false) : undefined}
        saveLabel={existing ? "Entwurf speichern" : "Als Entwurf anlegen"}
      />

      <Card className="flex flex-col gap-4">
        <div className="grid gap-4 md:grid-cols-3">
          <PartyPicker
            label="Lieferant"
            only="supplier"
            hint="optional, aus dem Kundenstamm"
            value={partyId ? { id: partyId, display_name: partyName || "Lieferant" } : null}
            onChange={(p) => {
              setPartyId(p?.id ?? null);
              setPartyName(p?.display_name ?? "");
              setInvoiceId(null);
              setTouched(true);
            }}
            error={errors.party_id}
          />
          <Field label="Eingangsdatum" error={errors.receipt_date}>
            {(fid) => (
              <Input
                id={fid}
                type="date"
                value={day}
                max={todayIso()}
                onChange={(e) => {
                  setDay(e.target.value);
                  setTouched(true);
                }}
              />
            )}
          </Field>
          <Field label="Lieferschein des Lieferanten" error={errors.delivery_note}>
            {(fid) => (
              <Input
                id={fid}
                value={deliveryNote}
                maxLength={60}
                onChange={(e) => {
                  setDeliveryNote(e.target.value);
                  setTouched(true);
                }}
              />
            )}
          </Field>
        </div>
        {invoicesActive && (
          <div className="flex flex-wrap items-start gap-3">
            <div className="min-w-[260px] flex-1">
              <InvoiceSelect
                partyId={partyId}
                value={invoiceId}
                onChange={(v) => {
                  setInvoiceId(v);
                  setTouched(true);
                }}
                error={errors.invoice_id}
              />
            </div>
            {invoiceId && (
              <div className="pt-6">
                <Button type="button" onClick={() => void takeOver()}>
                  Positionen übernehmen
                </Button>
              </div>
            )}
          </div>
        )}
        <Field label="Notiz" error={errors.note}>
          {(fid) => (
            <Textarea
              id={fid}
              rows={2}
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
                setTouched(true);
              }}
            />
          )}
        </Field>
      </Card>
      {existing?.purchase_order_id && (
        <p className="m-0 text-[13px] text-muted">
          Zur Bestellung <PurchaseLink receipt={existing} />: Prüfe die Mengen, trage nur ein, was angekommen ist, und buche.
        </p>
      )}
      {existing && <InvoiceHints hints={existing.invoice_hints} />}

      <Card className="flex flex-col gap-3">
        <CardTitle title="Positionen" sub="Lagerfähige Artikel und Varianten; die Mengen werden beim Buchen zugebucht." />
        {lines.length === 0 && <p className="m-0 text-muted">Noch keine Position.</p>}
        {lines.map((l, i) => (
          <div key={l.key} className="flex flex-wrap items-start gap-2 border-t border-line-soft pt-3">
            <div className="min-w-[220px] flex-1 pt-2">
              <Link to={`/artikel/${l.item_id}`}>{l.label}</Link>
              {errors[`lines.${i}.item_id`] && <div className="text-[12px] text-warn-text">{errors[`lines.${i}.item_id`]}</div>}
            </div>
            <div className="w-[120px]">
              <Input
                aria-label={`Position ${i + 1}: Menge`}
                inputMode="decimal"
                value={l.quantity}
                aria-invalid={errors[`lines.${i}.quantity`] ? true : undefined}
                onChange={(e) => updateLine(l.key, { quantity: e.target.value })}
              />
              {errors[`lines.${i}.quantity`] && <div className="text-[12px] text-warn-text">{errors[`lines.${i}.quantity`]}</div>}
            </div>
            <div className="min-w-[180px] flex-1">
              <Input
                aria-label={`Position ${i + 1}: Notiz`}
                placeholder="Notiz (optional)"
                value={l.note}
                onChange={(e) => updateLine(l.key, { note: e.target.value })}
              />
            </div>
            <IconButton
              label={`Position ${i + 1} entfernen`}
              onClick={() => {
                setLines((rows) => rows.filter((r) => r.key !== l.key));
                setTouched(true);
              }}
            >
              <Trash2 size={15} aria-hidden="true" />
            </IconButton>
          </div>
        ))}
        <ProductAdd
          onAdd={(itemId, label) => {
            setLines((rows) => {
              const found = rows.find((r) => r.item_id === itemId);
              if (found) return rows;
              return [...rows, { key: newKey(), item_id: itemId, label, quantity: "1", note: "" }];
            });
            setTouched(true);
          }}
        />
      </Card>

      {existing && <ScanCard receipt={existing} />}
      {!existing && <p className="m-0 text-[13px] text-muted">Den Scan des Lieferscheins kannst du nach dem Speichern anhängen.</p>}

      {errors.form && <ErrorBox message={errors.form} />}
      {message && (
        <p role="status" className="m-0 text-good-text">
          {message}
        </p>
      )}
    </div>
  );
}

/** Bestellung beim Lieferanten (Modul Bestellungen, seit 0.72); ohne das Modul nur die Nummer. */
function PurchaseLink({ receipt }: { receipt: Receipt }) {
  const active = useMe().data?.modules.includes("bestellungen") ?? false;
  if (!active) return receipt.purchase_order_number;
  return <Link to={`/bestellungen/${receipt.purchase_order_id}`}>{receipt.purchase_order_number}</Link>;
}

/** Auswahl einer gebuchten Eingangsrechnung des Lieferanten. */
function InvoiceSelect({
  partyId,
  value,
  onChange,
  error,
  label = "Eingangsrechnung",
}: {
  partyId: string | null;
  value: string | null;
  onChange: (id: string | null) => void;
  error?: string;
  label?: string;
}) {
  const choices = useInvoiceChoices(partyId, true);
  const options = choices.data ?? [];
  const hint = !partyId ? "erst den Lieferanten wählen" : "gebuchte Rechnungen des Lieferanten";
  return (
    <Field label={label} hint={hint} error={error}>
      {(fid) => (
        <Select id={fid} value={value ?? ""} disabled={!partyId} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">keine</option>
          {value && !options.some((o) => o.id === value) && <option value={value}>verknüpfte Rechnung</option>}
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {invoiceLabel(o)}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}

function InvoiceHints({ hints }: { hints: string[] }) {
  if (hints.length === 0) return null;
  return (
    <div role="status" className="flex flex-col gap-1 border border-warn bg-warn-bg p-4 text-[13px] text-warn-text">
      <strong>Abweichungen zur Rechnung</strong>
      {hints.map((h) => (
        <span key={h}>{h}</span>
      ))}
    </div>
  );
}

/** Eingangsrechnung eines gebuchten Wareneingangs: anzeigen, zuordnen, ändern, lösen. */
function InvoiceRow({ receipt }: { receipt: Receipt }) {
  const canWrite = useCan("lager.write");
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(receipt.invoice_id);
  const [error, setError] = useState<string | undefined>();
  const link = useLagerMutation((invoice_id: string | null) =>
    http.put<Receipt>(`/api/lager/receipts/${receipt.id}/invoice`, { invoice_id }),
  );

  async function save(next: string | null) {
    setError(undefined);
    try {
      await link.mutateAsync(next);
      setEditing(false);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.invoice_id ?? err.message);
    }
  }

  const mayEdit = canWrite && receipt.status === "booked";
  if (editing)
    return (
      <div className="flex flex-wrap items-start gap-2">
        <div className="min-w-[260px] flex-1">
          <InvoiceSelect partyId={receipt.party_id} value={value} onChange={setValue} error={error} />
        </div>
        <div className="flex gap-2 pt-6">
          <Button variant="primary" disabled={link.isPending} onClick={() => void save(value)}>
            Speichern
          </Button>
          <Button variant="ghost" onClick={() => setEditing(false)}>
            Abbrechen
          </Button>
        </div>
      </div>
    );
  return (
    <div className="flex flex-wrap items-center gap-2">
      {receipt.invoice_id ? (
        <Link to={`/eingangsrechnungen/${receipt.invoice_id}`} className="font-mono">
          {receipt.invoice_number}
        </Link>
      ) : (
        <span className="text-muted">keine</span>
      )}
      {mayEdit && (
        <Button variant="ghost" onClick={() => setEditing(true)}>
          {receipt.invoice_id ? "Ändern" : "Zuordnen"}
        </Button>
      )}
      {mayEdit && receipt.invoice_id && (
        <Button variant="ghost" disabled={link.isPending} onClick={() => void save(null)}>
          Lösen
        </Button>
      )}
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}

function ProductAdd({ onAdd }: { onAdd: (itemId: string, label: string) => void }) {
  const [q, setQ] = useState("");
  const hits = useProductSearch(q);
  return (
    <div className="relative max-w-[480px]">
      <Input
        type="search"
        aria-label="Artikel hinzufügen"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Artikel hinzufügen: Nummer, Bezeichnung, EAN …"
      />
      {q.trim() && (
        <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
          {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
          {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein lagerfähiger Artikel gefunden.</li>}
          {hits.data?.map((h) => (
            <li key={h.item_id}>
              <button
                type="button"
                onClick={() => {
                  onAdd(h.item_id, `${h.number} ${h.name}`);
                  setQ("");
                }}
                className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
              >
                <span>
                  <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.name}
                </span>
                <span className="text-muted tabular-nums">Bestand {formatQty(h.stock)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ScanCard({ receipt }: { receipt: Receipt }) {
  const canWrite = useCan("lager.write");
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const upload = useLagerMutation((file: File) => {
    const form = new FormData();
    form.append("file", file);
    return http.upload<Receipt>(`/api/lager/receipts/${receipt.id}/file`, form);
  });
  const remove = useLagerMutation(() => http.del(`/api/lager/receipts/${receipt.id}/file`));
  const mayUpload = canWrite && (receipt.status === "draft" || (receipt.status === "booked" && !receipt.file_name));

  async function pick(file: File | undefined) {
    if (!file) return;
    setError(null);
    try {
      await upload.mutateAsync(file);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Lieferschein-Scan" sub="PDF, PNG oder JPEG bis 20 MB" />
      {receipt.file_name ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>{receipt.file_name}</span>
          <Button
            variant="ghost"
            onClick={async () => saveBlob(await http.blob(`/api/lager/receipts/${receipt.id}/file`), receipt.file_name ?? "lieferschein")}
          >
            <Download size={15} aria-hidden="true" /> Herunterladen
          </Button>
          {canWrite && receipt.status === "draft" && (
            <IconButton label="Scan entfernen" onClick={() => remove.mutate(undefined)}>
              <Trash2 size={15} aria-hidden="true" />
            </IconButton>
          )}
        </div>
      ) : (
        <p className="m-0 text-muted">Noch kein Scan.</p>
      )}
      {mayUpload && (
        <div>
          <input
            ref={input}
            type="file"
            accept="application/pdf,image/png,image/jpeg"
            className="hidden"
            aria-label="Scan auswählen"
            onChange={(e) => {
              void pick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <Button onClick={() => input.current?.click()} disabled={upload.isPending}>
            <Upload size={15} aria-hidden="true" /> {receipt.file_name ? "Scan ersetzen" : "Scan anhängen"}
          </Button>
        </div>
      )}
      {error && <ErrorBox message={error} />}
    </Card>
  );
}

function Booked({ receipt }: { receipt: Receipt }) {
  const canWrite = useCan("lager.write");
  const dialog = useDialog();
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const cancel = useLagerMutation((reason: string) =>
    http.post<Receipt>(`/api/lager/receipts/${receipt.id}/cancel`, { reason }),
  );

  async function doCancel() {
    const reason = await dialog.prompt({
      title: "Wareneingang stornieren?",
      message: "Storno bucht die Mengen wieder aus. Der Wareneingang bleibt mit Grund sichtbar.",
      label: "Grund",
      maxLength: 500,
      confirmLabel: "Stornieren",
      danger: true,
    });
    if (reason === null) return;
    setError(null);
    try {
      const r = await cancel.mutateAsync(reason);
      setWarnings(r.warnings);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.reason ?? err.message);
    }
  }

  const figures: Figure[] = [
    { label: "Eingang", value: formatDate(receipt.receipt_date) },
    { label: "Positionen", value: String(receipt.lines.length) },
  ];

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/lager/wareneingang", label: "Wareneingänge" }}
        number={receipt.number}
        title={`Wareneingang${receipt.party_name ? ` von ${receipt.party_name}` : ""}`}
        badges={<StatusBadge status={receipt.status} />}
        figures={figures}
        actions={
          canWrite &&
          receipt.status === "booked" && (
            <Button variant="ghost" disabled={cancel.isPending} onClick={() => void doCancel()}>
              <XCircle size={15} aria-hidden="true" /> Stornieren
            </Button>
          )
        }
      />
      {error && <ErrorBox message={error} />}
      {warnings.length > 0 && (
        <div role="status" className="flex flex-col gap-1 border border-warn bg-warn-bg p-4 text-warn-text">
          <strong>Storniert, aber:</strong>
          {warnings.map((w) => (
            <span key={w}>{w}</span>
          ))}
        </div>
      )}
      <Card>
        <dl className="m-0 grid gap-x-6 gap-y-2 text-[13.5px] sm:grid-cols-[auto_1fr]">
          <dt className="text-muted">Lieferant</dt>
          <dd className="m-0">{receipt.party_id ? <Link to={`/kunden/${receipt.party_id}`}>{receipt.party_name}</Link> : "–"}</dd>
          <dt className="text-muted">Eingangsdatum</dt>
          <dd className="m-0">{formatDate(receipt.receipt_date)}</dd>
          <dt className="text-muted">Lieferschein</dt>
          <dd className="m-0">{receipt.delivery_note ?? "–"}</dd>
          {receipt.purchase_order_id && (
            <>
              <dt className="text-muted">Bestellung</dt>
              <dd className="m-0">
                <PurchaseLink receipt={receipt} />
              </dd>
            </>
          )}
          {(receipt.invoices_enabled || receipt.invoice_id) && (
            <>
              <dt className="text-muted">Eingangsrechnung</dt>
              <dd className="m-0">
                {receipt.invoices_enabled ? <InvoiceRow receipt={receipt} /> : receipt.invoice_number}
              </dd>
            </>
          )}
          {receipt.note && (
            <>
              <dt className="text-muted">Notiz</dt>
              <dd className="m-0 whitespace-pre-line">{receipt.note}</dd>
            </>
          )}
          <dt className="text-muted">Gebucht</dt>
          <dd className="m-0">{formatDate(receipt.booked_at)}</dd>
          {receipt.status === "cancelled" && (
            <>
              <dt className="text-muted">Storniert</dt>
              <dd className="m-0">
                {formatDate(receipt.cancelled_at)}: {receipt.cancel_reason}
              </dd>
            </>
          )}
        </dl>
      </Card>
      {receipt.status === "booked" && <InvoiceHints hints={receipt.invoice_hints} />}
      <Card className="flex flex-col gap-2">
        <CardTitle title="Positionen" />
        <table className="w-full text-left text-[13px]">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Artikel</th>
              <th className="pb-1 font-medium">Notiz</th>
              <th className="pb-1 text-right font-medium">Menge</th>
            </tr>
          </thead>
          <tbody>
            {receipt.lines.map((l) => (
              <tr key={l.id} className="border-t border-line-soft">
                <td className="py-1.5 pr-3">
                  <Link to={`/artikel/${l.item_id}`}>
                    <span className="font-mono text-[12px] text-muted">{l.item_number}</span> {l.item_name}
                  </Link>
                </td>
                <td className="py-1.5 pr-3 text-muted">{l.note ?? ""}</td>
                <td className="py-1.5 text-right tabular-nums">{formatQty(l.quantity)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <ScanCard receipt={receipt} />
    </div>
  );
}
