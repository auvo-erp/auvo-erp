import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, http, Input, Textarea, useMe } from "@auvo/core";

import { type Order, type PartyDetail, useAuftraegeMutation } from "./api";

/** Liste aus Eingabe: Komma, Semikolon oder Leerzeichen trennen. */
export function splitAddresses(value: string): string[] {
  return value
    .split(/[,;\s]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

type Props = { order: Order; party: PartyDetail | undefined; contactId: string | null; onClose: () => void };

/** Was beim Senden passiert, je nach Stand des Auftrags. */
export function sendHint(order: Order): string {
  if (order.status === "draft") return "Der Auftrag wird dabei bestätigt (Nummer, PDF).";
  if (order.changed_since_confirmation) return "Der Auftrag wurde geändert: Es geht eine „Geänderte Auftragsbestätigung“ hinaus.";
  return "Die letzte Auftragsbestätigung wird angehängt.";
}

/** Auftragsbestätigung per Mail senden (Konto „Angebote“). */
export function SendCard({ order, party, contactId, onClose }: Props) {
  const me = useMe().data;
  const contact = party?.contacts.find((c) => c.id === contactId);
  const changed = order.changed_since_confirmation;
  const [to, setTo] = useState(() => contact?.email ?? party?.email ?? "");
  const [cc, setCc] = useState("");
  const [bccMe, setBccMe] = useState(true);
  const [subject, setSubject] = useState(() => {
    const what = changed ? "Geänderte Auftragsbestätigung" : "Auftragsbestätigung";
    const ref = order.customer_reference ? ` zu Ihrer Bestellung ${order.customer_reference}` : "";
    return `${what}${order.number ? ` ${order.number}` : ""}${ref}`;
  });
  const [body, setBody] = useState(
    () =>
      `Guten Tag,\n\nvielen Dank für Ihren Auftrag. Anbei erhalten Sie ${
        changed ? "die geänderte" : "unsere"
      } Auftragsbestätigung als PDF.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`,
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useAuftraegeMutation((data: unknown) => http.post<Order>(`/api/auftraege/orders/${order.id}/send`, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await send.mutateAsync({ to: splitAddresses(to), cc: splitAddresses(cc), bcc_me: bccMe, subject, body });
      onClose();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      // Fehler je Adresse ("to.0") am Feld zeigen
      const fields: Record<string, string> = {};
      for (const [k, v] of Object.entries(err.fields)) fields[k.split(".")[0]] = v;
      setErrors(fields);
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Auftragsbestätigung senden" sub={sendHint(order)} />
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <div className="grid items-start gap-3 md:grid-cols-2">
          <Field label="An" error={errors.to} hint="mehrere mit Komma trennen">
            {(id) => <Input id={id} type="email" multiple value={to} onChange={(e) => setTo(e.target.value)} />}
          </Field>
          <Field label="Kopie (CC)" error={errors.cc}>
            {(id) => <Input id={id} type="email" multiple value={cc} onChange={(e) => setCc(e.target.value)} />}
          </Field>
        </div>
        <Checkbox label="Blindkopie an mich" checked={bccMe} onChange={(e) => setBccMe(e.target.checked)} />
        <Field label="Betreff" error={errors.subject}>
          {(id) => <Input id={id} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} />}
        </Field>
        <Field label="Text" error={errors.body}>
          {(id) => <Textarea id={id} rows={7} value={body} onChange={(e) => setBody(e.target.value)} />}
        </Field>
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={send.isPending}>
            {order.status === "draft" ? "Bestätigen und senden" : "Senden"}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}
