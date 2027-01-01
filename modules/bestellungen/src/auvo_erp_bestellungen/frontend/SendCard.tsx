import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, http, Input, Textarea, useMe } from "@auvo/core";

import { type Order, orderUrl, type Party, useOrderMutation } from "./api";

const split = (value: string) => value.split(/[,;\s]+/).filter(Boolean);

/** Bestellung per Mail mit PDF; ein Entwurf wird dabei bestellt. */
export function SendCard({ order, party, onClose }: { order: Order; party: Party; onClose: () => void }) {
  const me = useMe().data;
  const contact = party.contacts.find((c) => c.id === order.contact_id);
  const what = order.revision > 1 ? "Geänderte Bestellung" : "Bestellung";
  const [to, setTo] = useState(contact?.email ?? party.email ?? "");
  const [cc, setCc] = useState("");
  const [bccMe, setBccMe] = useState(true);
  // Die Nummer entsteht erst beim Bestellen, der Server setzt sie ein
  const [subject, setSubject] = useState(`${what} ${order.number ?? "{nummer}"}`);
  const [body, setBody] = useState(
    `Guten Tag,\n\nanbei erhalten Sie unsere ${order.revision > 1 ? "geänderte " : ""}Bestellung als PDF. Bitte bestätigen Sie uns kurz den Eingang und den Liefertermin.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`,
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useOrderMutation((data: unknown) => http.post<Order>(`${orderUrl(order.id)}/send`, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await send.mutateAsync({ to: split(to), cc: split(cc), bcc_me: bccMe, subject, body });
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
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <CardTitle
          title={order.status === "draft" ? "Per Mail bestellen" : "Bestellung erneut senden"}
          sub={order.number ? "Das PDF hängt an." : "Das PDF hängt an; {nummer} wird durch die Bestellnummer ersetzt."}
        />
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
            {order.status === "draft" ? "Bestellen und senden" : "Senden"}
          </Button>
          <Button type="button" variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}
