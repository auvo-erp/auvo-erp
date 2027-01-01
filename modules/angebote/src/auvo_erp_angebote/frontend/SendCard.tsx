import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, http, Input, Textarea, useMe } from "@auvo/core";

import { type PartyDetail, type Quote, useAngeboteMutation, useOnline } from "./api";

/** Liste aus Eingabe: Komma, Semikolon oder Leerzeichen trennen. */
export function splitAddresses(value: string): string[] {
  return value
    .split(/[,;\s]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

/** Satz mit Link vor die Grußformel setzen, sonst ans Ende. */
export function withLink(body: string): string {
  if (body.includes("{link}")) return body;
  const text = "Hier können Sie das Angebot ansehen und direkt online annehmen:\n{link}";
  const at = body.search(/\n(Mit freundlichen Grüßen|Viele Grüße|Freundliche Grüße)/);
  return at < 0 ? `${body}\n\n${text}` : `${body.slice(0, at).trimEnd()}\n\n${text}\n${body.slice(at)}`;
}

type Props = { quote: Quote; party: PartyDetail | undefined; contactId: string | null; onClose: () => void };

/** Angebot per Mail senden (Konto „Angebote“); ein Entwurf wird dabei freigegeben. */
export function SendCard({ quote, party, contactId, onClose }: Props) {
  const me = useMe().data;
  const contact = party?.contacts.find((c) => c.id === contactId);
  const [to, setTo] = useState(() => contact?.email ?? party?.email ?? "");
  const [cc, setCc] = useState("");
  const [bccMe, setBccMe] = useState(true);
  const [subject, setSubject] = useState(() =>
    quote.number ? `Angebot ${quote.number}${quote.subject ? ` – ${quote.subject}` : ""}` : `Unser Angebot${quote.subject ? ` – ${quote.subject}` : ""}`,
  );
  const [body, setBody] = useState(
    () => `Guten Tag,\n\nanbei erhalten Sie unser Angebot als PDF.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`,
  );
  const portal = useOnline(quote.id).data;
  const [wanted, setWanted] = useState(true);
  // angenommene Angebote gehen nur noch als PDF hinaus
  const possible = !!portal?.ready && portal.gaps.length === 0 && quote.status !== "accepted";
  const online = possible && wanted;
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useAngeboteMutation((data: unknown) => http.post<Quote>(`/api/angebote/quotes/${quote.id}/send`, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await send.mutateAsync({ to: splitAddresses(to), cc: splitAddresses(cc), bcc_me: bccMe, subject, body: online ? withLink(body) : body, online });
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
      <CardTitle
        title="Angebot senden"
        sub={
          quote.status === "draft"
            ? "Das Angebot wird dabei freigegeben (Nummer, PDF) und danach gesperrt."
            : "Das gespeicherte PDF wird angehängt."
        }
      />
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
        {possible && (
          <Checkbox label="Link zum Annehmen im Kundenportal mitschicken" checked={wanted} onChange={(e) => setWanted(e.target.checked)} />
        )}
        {online && !body.includes("{link}") && (
          <p className="m-0 text-[12.5px] text-muted">Der Link steht vor der Grußformel. Für eine andere Stelle {"{link}"} in den Text schreiben.</p>
        )}
        {portal?.ready && portal.gaps.length > 0 && (
          <p className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
            Ohne Link: Privatkunden können noch nicht online bestellen. Es fehlt: {portal.gaps.join(", ")}.
          </p>
        )}
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={send.isPending}>
            {quote.status === "draft" ? "Freigeben und senden" : "Senden"}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}
