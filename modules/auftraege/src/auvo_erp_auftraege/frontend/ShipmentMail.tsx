import { type FormEvent, useState } from "react";

import { ApiError, Button, Checkbox, ErrorBox, Field, formatDate, http, Input, Textarea, useMe } from "@auvo/core";

import { type Order, type OrderShipments, type PartyDetail, type Shipment, useAuftraegeMutation } from "./api";
import { splitAddresses } from "./SendCard";

/** Vorschlag für die Versandmail, mit allen Paketen und ihren Links. */
export function mailText(order: Order, shipments: Shipment[], sender: string): { subject: string; body: string } {
  const parcels = shipments.filter((s) => !s.pickup);
  const ref = `Auftrag ${order.number ?? ""}`.trim();
  if (parcels.length === 0)
    return {
      subject: `${ref}: liegt zur Abholung bereit`,
      body: `Guten Tag,\n\nIhre Ware zu ${ref} liegt zur Abholung bereit.\n\nMit freundlichen Grüßen\n${sender}`,
    };
  const lines = parcels.map((s) => {
    const how = `${s.carrier && !s.method_name.includes(s.carrier) ? `${s.carrier} ` : ""}${s.method_name}`;
    const what = `${how}, verschickt am ${formatDate(s.shipped_on)}`;
    if (!s.tracking_number) return what;
    return `${what}\nSendungsnummer: ${s.tracking_number}${s.tracking_url ? `\nVerfolgen: ${s.tracking_url}` : ""}`;
  });
  return {
    subject: `${ref}: Ihre Ware ist unterwegs`,
    body: `Guten Tag,\n\nIhre Ware zu ${ref} ist unterwegs.\n\n${lines.join("\n\n")}\n\nMit freundlichen Grüßen\n${sender}`,
  };
}

type Props = { order: Order; party: PartyDetail | undefined; contactId: string | null; shipments: Shipment[]; onClose: () => void };

/** Versandmail: Text prüfen und senden. */
export function ShipmentMail({ order, party, contactId, shipments, onClose }: Props) {
  const me = useMe().data;
  const contact = party?.contacts.find((c) => c.id === contactId);
  const [draft] = useState(() => mailText(order, shipments, me?.user.display_name ?? ""));
  const [to, setTo] = useState(() => contact?.email ?? party?.email ?? "");
  const [bccMe, setBccMe] = useState(true);
  const [attach, setAttach] = useState(false);
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useAuftraegeMutation((data: unknown) => http.post<OrderShipments>(`/api/auftraege/orders/${order.id}/shipments/mail`, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await send.mutateAsync({
        to: splitAddresses(to),
        bcc_me: bccMe,
        subject,
        body,
        attach_delivery_note: attach,
        shipment_ids: shipments.map((s) => s.id),
      });
      onClose();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      const fields: Record<string, string> = {};
      for (const [k, v] of Object.entries(err.fields)) fields[k.split(".")[0]] = v;
      setErrors(fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} aria-label="Versandmail" className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <Field label="An" error={errors.to} hint="mehrere mit Komma trennen">
        {(id) => <Input id={id} type="email" multiple value={to} onChange={(e) => setTo(e.target.value)} />}
      </Field>
      <Field label="Betreff" error={errors.subject}>
        {(id) => <Input id={id} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} />}
      </Field>
      <Field label="Text" error={errors.body}>
        {(id) => <Textarea id={id} rows={11} value={body} onChange={(e) => setBody(e.target.value)} />}
      </Field>
      <Checkbox label="Lieferschein als PDF anhängen" checked={attach} onChange={(e) => setAttach(e.target.checked)} />
      <Checkbox label="Blindkopie an mich" checked={bccMe} onChange={(e) => setBccMe(e.target.checked)} />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={send.isPending}>
          Senden
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
