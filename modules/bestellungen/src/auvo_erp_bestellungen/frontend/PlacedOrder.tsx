import { Download, FileText, Mail, PackageCheck, Pencil, X, XCircle } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  DetailTabs,
  ErrorBox,
  Field,
  FlowBar,
  FlowTab,
  formatDate,
  formatMoney,
  fromInput,
  HistoryCard,
  http,
  IconButton,
  Input,
  Link,
  saveBlob,
  Select,
  Textarea,
  toInput,
  useCan,
  useDialog,
  useNavigate,
  useUnsavedChanges,
} from "@auvo/core";

import { CHANNEL_LABEL, formatQty, type Line, type Order, orderUrl, useOrderMutation, useParty, useReceiptChoices } from "./api";
import { OrderInvoicesCard } from "./OrderInvoicesCard";
import { SendCard } from "./SendCard";
import { StatusBadge } from "./StatusBadge";

const RECEIPT_STATUS = { draft: "Entwurf", booked: "gebucht", cancelled: "storniert" } as const;

/** Abgeschickte Bestellung: Lieferungen verfolgen, Wareneingang anlegen, abschließen. */
export function PlacedOrder({ order }: { order: Order }) {
  const canWrite = useCan("bestellungen.write");
  const canStock = useCan("lager.write") && canWrite && order.stock_enabled;
  const navigate = useNavigate();
  const dialog = useDialog();
  const party = useParty(order.party_id).data;
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const url = orderUrl(order.id);
  const act = useOrderMutation(({ action, data }: { action: string; data?: unknown }) => http.post<Order>(`${url}/${action}`, data ?? {}));
  const receive = useOrderMutation(() => http.post<{ receipt_id: string }>(`${url}/receipt`));
  const canHistory = useCan("audit.view");
  const form = useDetails(order);
  useUnsavedChanges(canWrite && form.dirty);
  const open = order.status === "ordered" || order.status === "partial";
  const stockOpen = order.lines.some((l) => l.via_stock && Number(l.open) > 0);

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setError(null);
    try {
      return await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  async function toReceipt() {
    const r = await run(() => receive.mutateAsync(undefined));
    if (r) navigate(`/lager/wareneingang/${r.receipt_id}`);
  }

  async function withReason(action: "close" | "cancel") {
    const reason = await dialog.prompt({
      title: action === "close" ? "Bestellung abschließen?" : `Bestellung ${order.number} stornieren?`,
      message:
        action === "close"
          ? "Was noch offen ist, kommt nicht mehr und zählt wieder zum Bedarf."
          : "Der Lieferant erfährt davon nichts; sag ihm selbst Bescheid.",
      label: "Grund (optional)", minLength: 0,
      confirmLabel: action === "close" ? "Abschließen" : "Stornieren",
    });
    if (reason !== null) await run(() => act.mutateAsync({ action, data: { reason } }));
  }

  async function revise() {
    const ok = await dialog.confirm({
      title: "Bestellung wieder öffnen?",
      message: "Sie wird wieder zum Entwurf und muss danach neu abgeschickt werden. Die Nummer bleibt.",
      confirmLabel: "Öffnen",
    });
    if (ok) await run(() => act.mutateAsync({ action: "revise" }));
  }

  const details = (
    <>
      <Card className="flex flex-col gap-3">
        <CardTitle title="Positionen" sub={order.channel ? `Bestellt ${CHANNEL_LABEL[order.channel]}` : undefined} />
        <ul className="m-0 flex list-none flex-col p-0">
          {order.lines.map((l) => (
            <PlacedLine key={l.id} order={order} line={l} canWrite={canWrite && order.status !== "cancelled"} />
          ))}
        </ul>
      </Card>

      {order.stock_enabled && order.lines.some((l) => l.via_stock) && <Receipts order={order} canLink={canStock && open} canUnlink={canStock} />}
      <OrderInvoicesCard orderId={order.id} cancelled={order.status === "cancelled"} />
      <Details order={order} canWrite={canWrite} form={form} />
    </>
  );

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/bestellungen", label: "Bestellungen" }}
        number={order.number}
        title={`Bestellung bei ${order.party_name}`}
        badges={<StatusBadge order={order} />}
        figures={[
          { label: "Bestellt", value: formatDate(order.order_date) },
          ...(order.expected_date ? [{ label: "Liefertermin", value: formatDate(order.expected_date), tone: order.overdue ? ("warn" as const) : undefined }] : []),
          { label: "Summe netto", value: formatMoney(order.total_net) },
        ]}
        actions={
          open && canStock && stockOpen ? (
            <Button variant="primary" disabled={receive.isPending} onClick={() => void toReceipt()}>
              <PackageCheck size={15} aria-hidden="true" /> Ware ist da
            </Button>
          ) : undefined
        }
      />
      <FlowBar kind="bestellungen.order" id={order.id} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={async () => saveBlob(await http.blob(`${url}/pdf`), `Bestellung_${order.number}.pdf`)}>
          <FileText size={15} aria-hidden="true" /> PDF
        </Button>
        <Button onClick={async () => saveBlob(await http.blob(`${url}/csv`), `Bestellung_${order.number}.csv`)}>
          <Download size={15} aria-hidden="true" /> CSV
        </Button>
        {canWrite && open && !sending && (
          <Button onClick={() => setSending(true)}>
            <Mail size={15} aria-hidden="true" /> {order.sent_at ? "Erneut senden" : "Per Mail senden"}
          </Button>
        )}
        {canWrite && order.status === "ordered" && (
          <>
            <Button variant="ghost" onClick={() => void revise()}>
              <Pencil size={15} aria-hidden="true" /> Ändern
            </Button>
            <Button variant="ghost" onClick={() => void withReason("cancel")}>
              <XCircle size={15} aria-hidden="true" /> Stornieren
            </Button>
          </>
        )}
        {canWrite && open && (
          <Button variant="ghost" onClick={() => void withReason("close")}>
            Rest kommt nicht mehr
          </Button>
        )}
        {canWrite && order.status === "received" && order.closed_at && (
          <Button variant="ghost" onClick={() => void run(() => act.mutateAsync({ action: "reopen" }))}>
            Wieder öffnen
          </Button>
        )}
      </div>
      <ErrorBox message={error} />
      {(order.closed_at || order.cancelled_at) && (
        <p className="m-0 text-muted">
          {order.cancelled_at ? `Storniert am ${formatDate(order.cancelled_at)}` : `Von Hand abgeschlossen am ${formatDate(order.closed_at)}`}
          {order.reason && `: ${order.reason}`}
        </p>
      )}
      {sending && party && <SendCard order={order} party={party} onClose={() => setSending(false)} />}

      <DetailTabs
        label="Bereiche der Bestellung"
        tabs={[
          { key: "details", label: "Bestellung", render: () => details },
          { key: "flow", label: "Belegfluss", render: () => <FlowTab kind="bestellungen.order" id={order.id} /> },
          { key: "history", label: "Verlauf", hidden: !canHistory, render: () => <HistoryCard entityType="bestellungen.order" entityId={order.id} /> },
        ]}
      />
    </div>
  );
}

function PlacedLine({ order, line, canWrite }: { order: Order; line: Line; canWrite: boolean }) {
  const [value, setValue] = useState(toInput(line.received));
  const [error, setError] = useState<string | null>(null);
  const save = useOrderMutation((quantity: string) => http.put<Order>(`${orderUrl(order.id)}/lines/${line.id}/received`, { quantity }));
  const more = Number(line.received) - Number(line.quantity);

  async function set(quantity: string | null) {
    if (quantity === null || Number(quantity) === Number(line.received)) return;
    setError(null);
    try {
      await save.mutateAsync(quantity);
      setValue(toInput(quantity));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.quantity ?? err.message);
    }
  }

  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-2 border-t border-line-soft py-2.5 first:border-0">
      <div className="min-w-[220px] flex-1">
        {line.item_id ? (
          <Link to={`/artikel/${line.item_id}`}>
            <span className="font-mono text-[12px] text-muted">{line.item_number}</span> {line.name}
          </Link>
        ) : (
          line.name
        )}
        <div className="text-[12px] text-muted">
          {[line.supplier_number, line.price_net && `${formatMoney(line.price_net)} netto`, line.note].filter(Boolean).join(" · ")}
          {line.sales_order_id && (
            <>
              {(line.supplier_number || line.price_net || line.note) && " · "}für <Link to={`/auftraege/${line.sales_order_id}`}>{line.sales_order_number}</Link>
            </>
          )}
        </div>
      </div>
      <div className="text-right text-[13px] tabular-nums">
        <div>{formatQty(line.quantity, line.unit)} bestellt</div>
        <div className={Number(line.open) > 0 ? "text-muted" : "text-good-text"}>
          {Number(line.open) > 0 ? `${formatQty(line.received)} geliefert, ${formatQty(line.open)} offen` : `${formatQty(line.received)} geliefert`}
        </div>
        {more > 0 && <div className="text-warn-text">{formatQty(more)} mehr als bestellt</div>}
      </div>
      {canWrite && !line.via_stock && (
        <div className="flex items-start gap-2">
          <div className="w-[84px]">
            <Input
              aria-label={`Geliefert: ${line.name}`}
              inputMode="decimal"
              value={value}
              disabled={save.isPending}
              onChange={(e) => setValue(e.target.value)}
              onBlur={() => void set(fromInput(value))}
            />
          </div>
          {Number(line.open) > 0 && (
            <Button type="button" disabled={save.isPending} onClick={() => void set(line.quantity)}>
              Alles da
            </Button>
          )}
          {error && <span className="text-[12px] text-warn-text">{error}</span>}
        </div>
      )}
    </li>
  );
}

/** Wareneingänge der Bestellung; vorhandene desselben Lieferanten lassen sich zuordnen. */
function Receipts({ order, canLink, canUnlink }: { order: Order; canLink: boolean; canUnlink: boolean }) {
  const choices = useReceiptChoices(order.id, canLink);
  const [picked, setPicked] = useState("");
  const [error, setError] = useState<string | null>(null);
  const url = `${orderUrl(order.id)}/receipts`;
  const link = useOrderMutation((receipt_id: string) => http.post<Order>(url, { receipt_id }));
  const unlink = useOrderMutation((id: string) => http.del(`${url}/${id}`));

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      setPicked("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Wareneingänge" sub="Gebuchte Wareneingänge zählen als geliefert." />
      {order.receipts.length === 0 && <p className="m-0 text-muted">Noch nichts angekommen.</p>}
      <ul className="m-0 flex list-none flex-col p-0 empty:hidden">
        {order.receipts.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-0">
            <Link to={`/lager/wareneingang/${r.id}`} className="font-mono text-[12.5px]">
              {r.number ?? "Entwurf"}
            </Link>
            <span className="text-muted">
              {formatDate(r.receipt_date)} · {formatQty(r.quantity)} Teile · {RECEIPT_STATUS[r.status]}
              {r.delivery_note && ` · Lieferschein ${r.delivery_note}`}
            </span>
            {canUnlink && r.status !== "cancelled" && (
              <IconButton label={`Zuordnung lösen: ${r.number ?? "Entwurf"}`} onClick={() => void run(() => unlink.mutateAsync(r.id))}>
                <X size={15} aria-hidden="true" />
              </IconButton>
            )}
          </li>
        ))}
      </ul>
      {canLink && !!choices.data?.length && (
        <div className="flex flex-wrap items-end gap-2 border-t border-line-soft pt-3">
          <div className="min-w-[240px] flex-1">
            <Field label="Schon erfassten Wareneingang zuordnen">
              {(id) => (
                <Select id={id} value={picked} onChange={(e) => setPicked(e.target.value)}>
                  <option value="">auswählen …</option>
                  {choices.data.map((r) => (
                    <option key={r.id} value={r.id}>
                      {[r.number ?? "Entwurf", formatDate(r.receipt_date), r.delivery_note].filter(Boolean).join(" · ")}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
          <Button type="button" disabled={!picked || link.isPending} onClick={() => void run(() => link.mutateAsync(picked))}>
            Zuordnen
          </Button>
        </div>
      )}
      <ErrorBox message={error} />
    </Card>
  );
}

/** Eingaben der Karte „Angaben“; sie gehören zur Seite, damit ein Tabwechsel sie nicht verwirft. */
function useDetails(order: Order) {
  const [reference, setReference] = useState(order.supplier_reference ?? "");
  const [expected, setExpected] = useState(order.expected_date ?? "");
  const [notes, setNotes] = useState(order.notes ?? "");
  const dirty = reference.trim() !== (order.supplier_reference ?? "") || expected !== (order.expected_date ?? "") || notes.trim() !== (order.notes ?? "");
  return { reference, setReference, expected, setExpected, notes, setNotes, dirty };
}

/** Angaben, die auch nach dem Bestellen änderbar sind. */
function Details({ order, canWrite, form }: { order: Order; canWrite: boolean; form: ReturnType<typeof useDetails> }) {
  const { reference, setReference, expected, setExpected, notes, setNotes, dirty } = form;
  const [error, setError] = useState<string | null>(null);
  const save = useOrderMutation(() =>
    http.patch<Order>(orderUrl(order.id), { supplier_reference: reference.trim() || null, expected_date: expected || null, notes: notes.trim() || null }),
  );

  async function submit() {
    setError(null);
    try {
      await save.mutateAsync(undefined);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(Object.values(err.fields)[0] ?? err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle title="Angaben" />
      <div className="grid items-start gap-4 md:grid-cols-2">
        <Field label="Nummer beim Lieferanten" hint="z. B. Bestellnummer im Webshop">
          {(id) => <Input id={id} value={reference} maxLength={60} disabled={!canWrite} onChange={(e) => setReference(e.target.value)} />}
        </Field>
        <Field label="Liefertermin">
          {(id) => <Input id={id} type="date" value={expected} disabled={!canWrite} onChange={(e) => setExpected(e.target.value)} />}
        </Field>
      </div>
      {order.message && (
        <p className="m-0 text-[13px] whitespace-pre-line">
          <span className="text-muted">Hinweis an den Lieferanten:</span> {order.message}
        </p>
      )}
      <Field label="Notizen" hint="nur intern">
        {(id) => <Textarea id={id} rows={2} value={notes} disabled={!canWrite} onChange={(e) => setNotes(e.target.value)} />}
      </Field>
      <ErrorBox message={error} />
      {canWrite && (
        <div>
          <Button type="button" variant="primary" disabled={!dirty || save.isPending} onClick={() => void submit()}>
            Angaben speichern
          </Button>
        </div>
      )}
    </Card>
  );
}
