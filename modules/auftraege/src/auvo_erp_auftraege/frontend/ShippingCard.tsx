// Karte „Versand“ am Auftrag (seit 0.89): Sendungen je Lieferschein, Label, Versandmail.
import { Ban, Copy, ExternalLink, FileDown, FileUp, Mail, PackagePlus, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  fromInput,
  http,
  Input,
  orNull,
  saveBlob,
  Select,
  toInput,
  useDialog,
} from "@auvo/core";

import {
  methodHint,
  type Order,
  type OrderShipments,
  type PartyDetail,
  type Shipment,
  todayIso,
  useAuftraegeMutation,
  useOrderShipments,
  useShippingMethods,
} from "./api";
import { LabelForm } from "./LabelForm";
import { ShipmentMail } from "./ShipmentMail";

type Props = { order: Order; party: PartyDetail | undefined; contactId: string | null; canWrite: boolean };

function uploadLabel(shipmentId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return http.upload<OrderShipments>(`/api/auftraege/shipments/${shipmentId}/label`, form, "PUT");
}

export function ShippingCard({ order, party, contactId, canWrite }: Props) {
  const data = useOrderShipments(order.id);
  /** Formular offen: „neu“, ID einer Sendung oder „mail:<ID>“ */
  const [open, setOpen] = useState<string | null>(null);
  const notes = order.documents.filter((d) => d.kind === "delivery_note" && !d.cancelled_at);
  const items = data.data?.items ?? [];
  const mailFor = items.find((s) => open === `mail:${s.id}`);
  const close = () => setOpen(null);

  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Versand" sub={data.data?.sendcloud ? "Label kaufen oder Sendungsnummer selbst eintragen." : "Label beim Paketdienst kaufen, Sendungsnummer hier eintragen."} />
        {canWrite && notes.length > 0 && open !== "neu" && (
          <Button onClick={() => setOpen("neu")}>
            <PackagePlus size={15} aria-hidden="true" /> Sendung anlegen
          </Button>
        )}
      </div>
      <ErrorBox message={data.error?.message} />
      {data.data && data.data.address.length > 0 && <Address lines={data.data.address} />}
      {open === "neu" && <ShipmentForm order={order} onClose={close} />}
      {items.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {items.map((s) => (
            <li key={s.id} className="flex flex-col gap-3 border-t border-line-soft py-3">
              {open === s.id ? (
                <ShipmentForm order={order} existing={s} onClose={close} />
              ) : (
                <Row shipment={s} canWrite={canWrite} onEdit={() => setOpen(s.id)} onMail={() => setOpen(`mail:${s.id}`)} />
              )}
              {mailFor?.id === s.id && (
                <ShipmentMail
                  order={order}
                  party={party}
                  contactId={contactId}
                  // alle Pakete desselben Lieferscheins in einer Mail
                  shipments={items.filter((x) => x.document_id === s.document_id && (!x.label_state || x.label_state === "bought"))}
                  onClose={close}
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** Lieferanschrift, jede Zeile einzeln kopierbar für das Formular des Paketdienstes. */
function Address({ lines }: { lines: string[] }) {
  return (
    <div>
      <div className="mb-1 text-[12.5px] text-muted">Lieferanschrift (Zeile antippen zum Kopieren)</div>
      <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
        {[...new Set(lines)].map((line) => (
          <li key={line}>
            <Button variant="ghost" aria-label={`${line} kopieren`} onClick={() => void navigator.clipboard?.writeText(line)}>
              {line} <Copy size={13} aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Row({ shipment: s, canWrite, onEdit, onMail }: { shipment: Shipment; canWrite: boolean; onEdit: () => void; onMail: () => void }) {
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);
  const base = `/api/auftraege/shipments/${s.id}`;
  const remove = useAuftraegeMutation(() => http.del(base));
  const label = useAuftraegeMutation((file: File) => uploadLabel(s.id, file));
  const check = useAuftraegeMutation(() => http.post(`${base}/label/check`));
  const cancel = useAuftraegeMutation(() => http.post(`${base}/label/cancel`));
  const valid = !s.label_state || s.label_state === "bought";

  async function run(fn: () => Promise<unknown>) {
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.fields.file ?? err.message);
    }
  }
  const del = () =>
    run(async () => {
      const ok = await dialog.confirm({
        title: "Sendung entfernen?",
        message: "Nur für falsch erfasste Sendungen. Das abgelegte Label wird mit gelöscht.",
        confirmLabel: "Entfernen",
        danger: true,
      });
      if (ok) await remove.mutateAsync(undefined);
    });
  const cancelLabel = () =>
    run(async () => {
      const ok = await dialog.confirm({
        title: "Label stornieren?",
        message: "Nur, wenn das Paket noch nicht abgegeben ist. Ein storniertes Label darfst du nicht mehr verwenden.",
        confirmLabel: "Label stornieren",
        danger: true,
      });
      if (ok) await cancel.mutateAsync(undefined);
    });
  const details = [
    formatDate(s.shipped_on),
    s.weight && `${Number(s.weight).toLocaleString("de-DE")} kg`,
    s.cost && `Porto ${formatMoney(s.cost)}`,
    `Lieferschein ${s.document_number ?? ""}`.trim(),
    s.sent_at && `Mail am ${formatDate(s.sent_at)}`,
  ];

  return (
    <div className="flex flex-col gap-2">
      <div>
        <span className="font-semibold">{s.method_name}</span>
        {s.tracking_number && <span className="font-mono text-[12.5px] break-all"> {s.tracking_number}</span>}
        {s.document_cancelled && (
          <span className="ml-2">
            <Badge tone="cancelled">Lieferschein storniert</Badge>
          </span>
        )}
        {s.label_state === "cancelled" && (
          <span className="ml-2">
            <Badge tone="cancelled">Label storniert</Badge>
          </span>
        )}
        {s.label_state === "cancelling" && (
          <span className="ml-2">
            <Badge tone="warn">Storno angefragt</Badge>
          </span>
        )}
        <span className="block text-[12.5px] text-muted">{details.filter(Boolean).join(" · ")}</span>
        {s.note && <span className="block text-[12.5px]">{s.note}</span>}
        {s.label_state === "pending" && (
          <p className="mt-2 mb-0 border border-warn bg-warn-bg px-3 py-2 text-warn-text">
            Sendcloud hat auf den Kauf nicht geantwortet. Ob das Label gekauft wurde, ist offen. Bitte nachsehen und nicht neu kaufen.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {s.tracking_url && valid && (
          <a
            href={s.tracking_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-2 py-1.5 text-accent no-underline hover:underline"
          >
            <ExternalLink size={15} aria-hidden="true" /> Verfolgen
          </a>
        )}
        {s.has_label && valid && (
          <Button
            variant="ghost"
            onClick={() => void run(async () => saveBlob(await http.blob(`${base}/label`), `Label_${s.tracking_number ?? s.shipped_on}.pdf`))}
          >
            <FileDown size={15} aria-hidden="true" /> Label
          </Button>
        )}
        {canWrite && s.label_state && (s.label_state === "pending" || s.label_state === "cancelling" || !s.has_label) && s.label_state !== "cancelled" && (
          <Button onClick={() => void run(() => check.mutateAsync(undefined))} disabled={check.isPending}>
            <RefreshCw size={15} aria-hidden="true" /> {check.isPending ? "Sieht nach …" : "Bei Sendcloud nachsehen"}
          </Button>
        )}
        {canWrite && !s.pickup && !s.label_state && (
          <label className="inline-flex cursor-pointer items-center gap-1.5 px-2 py-1.5 text-muted focus-within:outline-2 hover:text-text">
            <FileUp size={15} aria-hidden="true" /> {label.isPending ? "Lädt …" : s.has_label ? "Label ersetzen" : "Label ablegen (PDF)"}
            <input
              type="file"
              accept="application/pdf,.pdf"
              className="sr-only"
              disabled={label.isPending}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void run(() => label.mutateAsync(file));
              }}
            />
          </label>
        )}
        {canWrite && !s.document_cancelled && valid && (
          <Button variant="ghost" onClick={onMail}>
            <Mail size={15} aria-hidden="true" /> {s.sent_at ? "Mail erneut senden" : "Versandmail senden"}
          </Button>
        )}
        {canWrite && (
          <>
            <Button variant="ghost" onClick={onEdit}>
              <Pencil size={15} aria-hidden="true" /> Ändern
            </Button>
            {s.label_state === "bought" && (
              <Button variant="ghost" onClick={() => void cancelLabel()} disabled={cancel.isPending}>
                <Ban size={15} aria-hidden="true" /> Label stornieren
              </Button>
            )}
            {(!s.label_state || s.label_state === "cancelled") && (
              <Button variant="ghost" onClick={() => void del()} disabled={remove.isPending}>
                <Trash2 size={15} aria-hidden="true" /> Entfernen
              </Button>
            )}
          </>
        )}
      </div>
      <ErrorBox message={message} />
    </div>
  );
}

function ShipmentForm({ order, existing, onClose }: { order: Order; existing?: Shipment; onClose: () => void }) {
  const methods = useShippingMethods();
  const notes = order.documents.filter((d) => d.kind === "delivery_note" && !d.cancelled_at);
  const [document, setDocument] = useState(notes.at(-1)?.id ?? "");
  const [methodId, setMethodId] = useState(existing?.method_id ?? "");
  const [day, setDay] = useState(existing?.shipped_on ?? todayIso());
  const [number, setNumber] = useState(existing?.tracking_number ?? "");
  const [weight, setWeight] = useState(existing?.weight ? toInput(String(Number(existing.weight))) : "");
  // null: noch nicht angefasst, dann gilt das übliche Porto der Versandart
  const [cost, setCost] = useState<string | null>(existing ? (existing.cost ? toInput(existing.cost) : "") : null);
  const [note, setNote] = useState(existing?.note ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const method = methods.data?.find((m) => m.id === methodId);
  const pickup = method ? method.pickup : !!existing?.pickup;
  const price = cost ?? (method?.price ? toInput(method.price) : "");
  const tooHeavy = !!method?.max_weight && Number(fromInput(weight) ?? 0) > Number(method.max_weight);
  const save = useAuftraegeMutation(async (body: Record<string, unknown>) => {
    if (existing) return http.patch<OrderShipments>(`/api/auftraege/shipments/${existing.id}`, body);
    return http.post<OrderShipments>(`/api/auftraege/orders/${order.id}/shipments`, { ...body, document_id: document });
  });
  const shipments = useOrderShipments(order.id).data;
  const known = shipments?.items;
  const buy = !existing && !!shipments?.sendcloud && !!method?.option_code;
  const fixed = !!existing?.label_state; // gekauftes Label: nur Datum, Porto und Notiz
  const label = useAuftraegeMutation(({ id, pdf }: { id: string; pdf: File }) => uploadLabel(id, pdf));
  /** Gespeichert, nur das Label wurde abgelehnt: nicht noch einmal anlegen */
  const [created, setCreated] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      let id = existing?.id ?? created;
      if (!created) {
        const result = await save.mutateAsync({
          method_id: methodId || null,
          shipped_on: day || null,
          tracking_number: pickup ? null : orNull(number),
          weight: pickup ? null : fromInput(weight),
          cost: pickup ? null : fromInput(price),
          note: orNull(note),
        });
        id ??= result.items.find((s) => !known?.some((k) => k.id === s.id))?.id ?? null;
        if (!existing) setCreated(id);
      }
      if (file && id) await label.mutateAsync({ id, pdf: file });
      onClose();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  const fields = (
    <>
      <div className="grid grid-cols-1 items-start gap-3 md:grid-cols-3">
        {!existing && notes.length > 1 && (
          <Field label="Lieferschein" error={errors.document_id}>
            {(id) => (
              <Select id={id} value={document} onChange={(e) => setDocument(e.target.value)}>
                {notes.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.number ?? formatDate(d.created_at)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <Field label="Versandart" error={errors.method_id} hint={method ? methodHint(method) : undefined}>
          {(id) => (
            <Select id={id} value={methodId} disabled={fixed} onChange={(e) => setMethodId(e.target.value)}>
              <option value="">Bitte wählen</option>
              {existing && !methods.data?.some((m) => m.id === existing.method_id) && (
                <option value={existing.method_id}>{existing.method_name}</option>
              )}
              {methods.data?.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={pickup ? "Abholdatum" : "Versanddatum"} error={errors.shipped_on}>
          {(id) => <Input id={id} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}
        </Field>
        {!pickup && !buy && (
          <>
            <Field label="Sendungsnummer" error={errors.tracking_number}>
              {(id) => <Input id={id} value={number} maxLength={80} disabled={fixed} autoComplete="off" onChange={(e) => setNumber(e.target.value)} />}
            </Field>
            <Field
              label="Gewicht (kg)"
              error={errors.weight ?? (tooHeavy ? `Mehr als ${Number(method?.max_weight).toLocaleString("de-DE")} kg erlaubt diese Versandart nicht` : undefined)}
            >
              {(id) => <Input id={id} inputMode="decimal" value={weight} disabled={fixed} onChange={(e) => setWeight(e.target.value)} />}
            </Field>
            <Field label="Porto (€)" error={errors.cost} hint="nur für die Übersicht">
              {(id) => <Input id={id} inputMode="decimal" value={price} onChange={(e) => setCost(e.target.value)} />}
            </Field>
            {!existing && (
              <Field label="Label (PDF)" error={errors.file}>
                {(id) => <input id={id} type="file" className="w-full min-w-0" accept="application/pdf,.pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
              </Field>
            )}
          </>
        )}
        <Field label="Notiz (intern)" error={errors.note}>
          {(id) => <Input id={id} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </div>
    </>
  );
  if (buy && method)
    return (
      <div className="flex flex-col gap-3 border border-line-soft bg-head p-3">
        {fields}
        <LabelForm
          key={method.id}
          orderId={order.id}
          documentId={document}
          method={method}
          recipient={shipments.recipient}
          shippedOn={day}
          note={orNull(note)}
          onClose={onClose}
        />
      </div>
    );
  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      {fields}
      {created && <p className="m-0 text-warn-text">Die Sendung ist gespeichert, nur das Label fehlt noch.</p>}
      <ErrorBox message={message ?? methods.error?.message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending || label.isPending || !methodId}>
          Speichern
        </Button>
        <Button variant="ghost" onClick={onClose}>
          {created ? "Schließen" : "Abbrechen"}
        </Button>
      </div>
    </form>
  );
}
