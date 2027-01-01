import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, http, Input, Textarea, useDialog, useMe } from "@auvo/core";

import { invoiceRecipient, type Invoice, kindLabel, type PartyDetail, useRechnungenMutation } from "./api";

/** Liste aus Eingabe: Komma, Semikolon oder Leerzeichen trennen. */
export function splitAddresses(value: string): string[] {
  return value
    .split(/[,;\s]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

/** Was beim Senden passiert, je nach Stand der Rechnung. */
export function sendHint(inv: Pick<Invoice, "status">): string {
  if (inv.status === "draft") return "Die Rechnung wird dabei festgeschrieben (Nummer, PDF) und ist danach unveränderbar.";
  return "Das beim Festschreiben aufbewahrte PDF wird angehängt.";
}

type Props = { invoice: Invoice; party: PartyDetail | undefined; contactId: string | null; onClose: () => void };

/** Rechnung per Mail senden (Konto „Rechnungen“). */
export function SendCard({ invoice, party, contactId, onClose }: Props) {
  const me = useMe().data;
  const label = kindLabel(invoice);
  const ref = invoice.customer_reference ? ` zu Ihrer Bestellung ${invoice.customer_reference}` : "";
  return (
    <MailCard
      title={`${label} senden`}
      hint={sendHint(invoice)}
      url={`/api/rechnungen/invoices/${invoice.id}/send`}
      to={invoiceRecipient(party, contactId)}
      subject={`${label}${invoice.number ? ` ${invoice.number}` : ""}${ref}`}
      subjectHint={invoice.number ? undefined : "die Nummer steht erst nach dem Festschreiben fest"}
      body={`Guten Tag,\n\nanbei erhalten Sie unsere ${label} als PDF.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`}
      confirm={invoice.status === "draft" ? "Rechnung festschreiben und senden? Sie ist danach unveränderbar." : undefined}
      submitLabel={invoice.status === "draft" ? "Festschreiben und senden" : "Senden"}
      onClose={onClose}
    />
  );
}

type MailProps = {
  title: string;
  hint: string;
  url: string;
  to: string;
  subject: string;
  subjectHint?: string;
  body: string;
  confirm?: string;
  submitLabel: string;
  onClose: () => void;
};

/** Mail mit Beleg senden (Rechnung, Mahnung): Empfänger, Kopie, Blindkopie an mich, Text. */
export function MailCard(props: MailProps) {
  const dialog = useDialog();
  const [to, setTo] = useState(props.to);
  const [cc, setCc] = useState("");
  const [bccMe, setBccMe] = useState(true);
  const [subject, setSubject] = useState(props.subject);
  const [body, setBody] = useState(props.body);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useRechnungenMutation((data: unknown) => http.post<unknown>(props.url, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (props.confirm && !(await dialog.confirm({ title: props.confirm, confirmLabel: "Senden" }))) return;
    setErrors({});
    setMessage(null);
    try {
      await send.mutateAsync({ to: splitAddresses(to), cc: splitAddresses(cc), bcc_me: bccMe, subject, body });
      props.onClose();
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
      <CardTitle title={props.title} sub={props.hint} />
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
        <Field label="Betreff" error={errors.subject} hint={props.subjectHint}>
          {(id) => <Input id={id} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} />}
        </Field>
        <Field label="Text" error={errors.body}>
          {(id) => <Textarea id={id} rows={7} value={body} onChange={(e) => setBody(e.target.value)} />}
        </Field>
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={send.isPending}>
            {props.submitLabel}
          </Button>
          <Button variant="ghost" onClick={props.onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}
