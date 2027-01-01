import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, FieldAction, formatDate, http, Input, Link, useCan } from "@auvo/core";

import { DUNNING_STATUS_LABEL, type Invoice, useRechnungenMutation } from "./api";

/** Mahnstand einer festgeschriebenen Rechnung: Verlauf der Mahnungen und Mahnsperre. */
export function DunningCard({ invoice }: { invoice: Invoice }) {
  const canDun = useCan("rechnungen.dunning");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const block = useRechnungenMutation((value: string | null) =>
    http.put<Invoice>(`/api/rechnungen/invoices/${invoice.id}/dunning-block`, { reason: value }),
  );
  const open = invoice.status === "open" || invoice.status === "partial";
  if (invoice.kind === "cancellation" || invoice.kind === "credit_note" || (!open && invoice.dunnings.length === 0)) return null;

  async function setBlock(e: FormEvent | null, value: string | null) {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await block.mutateAsync(value);
      setReason("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Mahnungen"
        sub={invoice.dunning_level ? `Mahnstufe ${invoice.dunning_level}, zuletzt am ${formatDate(invoice.last_dunned_at)}` : "Noch nicht gemahnt."}
      />
      {invoice.dunnings.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {invoice.dunnings.map((d) => (
            <li key={d.id} className="flex flex-wrap gap-x-3">
              <span className="w-24 text-muted">{formatDate(d.dunning_date)}</span>
              <Link to={`/rechnungen/mahnungen/${d.id}`} className="text-text hover:text-accent">
                {d.level_name} {d.number ?? "(Entwurf)"}
              </Link>
              <span className="text-faint">{DUNNING_STATUS_LABEL[d.status]}</span>
            </li>
          ))}
        </ul>
      )}
      {invoice.dunning_block ? (
        <div className="flex flex-wrap items-center gap-3 border border-line bg-head px-3.5 py-2.5">
          <span>
            <strong>Mahnsperre:</strong> {invoice.dunning_block}
          </span>
          {canDun && (
            <Button variant="ghost" disabled={block.isPending} onClick={() => setBlock(null, null)}>
              Aufheben
            </Button>
          )}
        </div>
      ) : (
        canDun &&
        open && (
          <form onSubmit={(e) => setBlock(e, reason)} className="grid items-start gap-3 md:grid-cols-[1fr_auto]" noValidate>
            <Field label="Mahnsperre setzen" error={errors.reason} hint="z. B. Reklamation, Ratenzahlung vereinbart">
              {(id) => <Input id={id} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />}
            </Field>
            <FieldAction>
              <Button type="submit" disabled={block.isPending || !reason.trim()}>
                Sperren
              </Button>
            </FieldAction>
          </form>
        )
      )}
      <ErrorBox message={message} />
    </Card>
  );
}
