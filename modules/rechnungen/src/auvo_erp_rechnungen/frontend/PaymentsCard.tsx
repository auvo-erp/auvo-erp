import { Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  Checkbox,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  fromInput,
  http,
  Input,
  Link,
  orNull,
  Select,
  toInput,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  type Invoice,
  MANUAL_METHODS,
  METHOD_LABEL,
  openAmount,
  type PaymentMethod,
  sourceLabel,
  suggestsSkonto,
  today,
  useRechnungenMutation,
  WRITE_OFF_LABEL,
  WRITE_OFFS,
  type WriteOffReason,
} from "./api";

/** Zahlungseingänge einer festgeschriebenen Rechnung: Liste, erfassen, falsche entfernen. */
export function PaymentsCard({ invoice }: { invoice: Invoice }) {
  const canPay = useCan("rechnungen.payments");
  const dialog = useDialog();
  const open = openAmount(invoice);
  const accepts = invoice.status !== "cancelled" && invoice.kind !== "cancellation";
  const [paidOn, setPaidOn] = useState(today);
  const [amount, setAmount] = useState(() => (open > 0 ? toInput(open.toFixed(2)) : ""));
  const [method, setMethod] = useState<PaymentMethod>("transfer");
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  // Rest als Skonto ausbuchen (Vorschlag bei Zahlung in der Skontofrist); null = Vorschlag folgen
  const [skontoChoice, setSkontoChoice] = useState<boolean | null>(null);
  const [writeOff, setWriteOff] = useState<WriteOffReason | null>(null);
  const [writeOffNote, setWriteOffNote] = useState("");
  // Datum der Ausbuchung: Standard ist der letzte Geldeingang (sonst heute), nicht der Tag der Erfassung
  const lastPaid = invoice.payments
    .filter((p) => Number(p.amount) > 0)
    .map((p) => p.paid_on)
    .sort()
    .at(-1);
  const [writeOffOn, setWriteOffOn] = useState(lastPaid ?? today);
  // bei bezahlten Rechnungen ist das Formular zu (nur für Erstattungen und Nachträge)
  const [formOpen, setFormOpen] = useState(false);
  const showForm = invoice.status !== "paid" || formOpen;
  const base = `/api/rechnungen/invoices/${invoice.id}/payments`;
  const add = useRechnungenMutation((body: unknown) => http.post<Invoice>(base, body));
  const remove = useRechnungenMutation((id: string) => http.del<Invoice>(`${base}/${id}`));
  const bookRest = useRechnungenMutation((body: unknown) =>
    http.post<Invoice>(`/api/rechnungen/invoices/${invoice.id}/write-off`, body),
  );
  const amountNumber = Number(fromInput(amount) ?? "");
  const skontoSuggested = suggestsSkonto(invoice, paidOn, amountNumber);
  const skontoRest = skontoSuggested ? Math.round((open - amountNumber) * 100) / 100 : 0;
  const withSkonto = skontoSuggested && (skontoChoice ?? true);
  const restOpen = (invoice.status === "open" || invoice.status === "partial") && open !== 0;

  function fail(err: unknown) {
    if (!(err instanceof ApiError)) throw err;
    setErrors(err.fields);
    setMessage(err.message);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const inv = await add.mutateAsync({
        paid_on: paidOn,
        amount: fromInput(amount),
        method,
        note: orNull(note),
        write_off_rest: withSkonto ? "skonto" : null,
      });
      const rest = openAmount(inv);
      setAmount(rest > 0 ? toInput(rest.toFixed(2)) : "");
      setNote("");
      setSkontoChoice(null);
    } catch (err) {
      fail(err);
    }
  }

  async function submitWriteOff(e: FormEvent) {
    e.preventDefault();
    if (!writeOff) return;
    setErrors({});
    setMessage(null);
    try {
      await bookRest.mutateAsync({ reason: writeOff, note: orNull(writeOffNote), booked_on: writeOffOn });
      setWriteOff(null);
      setWriteOffNote("");
      setAmount("");
    } catch (err) {
      fail(err);
    }
  }

  async function del(id: string, source: string | null) {
    const origin = sourceLabel(source);
    const extra = origin ? ` Sie stammt aus: ${origin}; die Buchung dort ist danach wieder offen.` : "";
    const ok = await dialog.confirm({
      title: "Zahlung entfernen?",
      message: `Der Eintrag bleibt im Protokoll.${extra}`,
      confirmLabel: "Entfernen",
      danger: true,
    });
    if (!ok) return;
    setMessage(null);
    try {
      await remove.mutateAsync(id);
    } catch (err) {
      fail(err);
    }
  }

  if (!accepts && invoice.payments.length === 0) return null;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Zahlungen"
        sub={`Bezahlt ${formatMoney(invoice.paid_amount)} von ${formatMoney(invoice.amount_due)}${
          accepts && open !== 0 ? ` · offen ${formatMoney(open)}` : ""
        }`}
      />
      {invoice.payments.length > 0 && (
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="py-1.5 font-semibold">DATUM</th>
              <th className="py-1.5 font-semibold">ART</th>
              <th className="py-1.5 font-semibold">NOTIZ</th>
              <th className="py-1.5 text-right font-semibold">BETRAG</th>
              <th className="py-1.5" aria-label="Aktionen" />
            </tr>
          </thead>
          <tbody>
            {invoice.payments.map((p) => (
              <tr key={p.id} className="border-t border-line-soft">
                <td className="py-2">{formatDate(p.paid_on)}</td>
                <td className="py-2 text-muted">
                  {METHOD_LABEL[p.method]}
                  {p.source && <span className="text-faint"> · {sourceLabel(p.source)}</span>}
                </td>
                <td className="py-2 text-muted">
                  {p.related_invoice_id ? (
                    <Link to={`/rechnungen/${p.related_invoice_id}`} className="text-muted hover:text-accent">
                      {p.note ?? "Beleg"}
                    </Link>
                  ) : (
                    (p.note ?? "")
                  )}
                </td>
                <td className="py-2 text-right tabular-nums">{formatMoney(p.amount)}</td>
                <td className="py-2 text-right">
                  {canPay && (
                    <Button
                      variant="ghost"
                      onClick={() => del(p.id, p.source)}
                      disabled={remove.isPending}
                      aria-label={`Zahlung vom ${formatDate(p.paid_on)} über ${formatMoney(p.amount)} entfernen`}
                    >
                      <Trash2 size={15} aria-hidden="true" />
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {canPay && accepts && !showForm && (
        <div>
          <Button variant="ghost" onClick={() => setFormOpen(true)}>
            Weitere Zahlung erfassen (z. B. Erstattung)
          </Button>
        </div>
      )}
      {canPay && accepts && showForm && (
        <form onSubmit={submit} className="flex flex-col gap-3" noValidate aria-label="Zahlung erfassen">
          <div className="grid items-start gap-3 md:grid-cols-[170px_150px_170px_1fr]">
            <Field label="Datum der neuen Zahlung" error={errors.paid_on}>
              {(id) => <Input id={id} type="date" value={paidOn} onChange={(e) => setPaidOn(e.target.value)} />}
            </Field>
            <Field label="Betrag €" error={errors.amount} hint="negativ: Erstattung">
              {(id) => <Input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}
            </Field>
            <Field label="Zahlungsart" error={errors.method}>
              {(id) => (
                <Select id={id} value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod)}>
                  {MANUAL_METHODS.map((m) => (
                    <option key={m} value={m}>
                      {METHOD_LABEL[m]}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Notiz" error={errors.note}>
              {(id) => <Input id={id} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />}
            </Field>
          </div>
          {skontoSuggested && (
            <Checkbox
              label={`Rest von ${formatMoney(skontoRest.toFixed(2))} als Skonto ausbuchen (Zahlung bis ${formatDate(
                invoice.skonto_until!,
              )})`}
              checked={withSkonto}
              onChange={(e) => setSkontoChoice(e.target.checked)}
            />
          )}
          <ErrorBox message={message} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={add.isPending}>
              Zahlung erfassen
            </Button>
            {restOpen && writeOff === null && (
              <Button variant="ghost" onClick={() => setWriteOff("skonto")}>
                Rest ausbuchen …
              </Button>
            )}
          </div>
        </form>
      )}
      {canPay && accepts && restOpen && writeOff !== null && (
        <form
          onSubmit={submitWriteOff}
          className="flex flex-col gap-3 border border-line-soft p-3"
          aria-label="Rest ausbuchen"
          noValidate
        >
          <p className="m-0 text-muted">
            Offenen Rest von {formatMoney(open.toFixed(2))} ausbuchen. Die Rechnung gilt dann als ausgeglichen; die
            Ausbuchung lässt sich wieder entfernen.
          </p>
          <div className="grid items-start gap-3 md:grid-cols-[170px_220px_1fr]">
            <Field label="Datum" error={errors.booked_on} hint="z. B. Tag der Zahlung mit Abzug">
              {(id) => <Input id={id} type="date" value={writeOffOn} onChange={(e) => setWriteOffOn(e.target.value)} />}
            </Field>
            <Field label="Grund" error={errors.reason}>
              {(id) => (
                <Select id={id} value={writeOff} onChange={(e) => setWriteOff(e.target.value as WriteOffReason)}>
                  {WRITE_OFFS.map((r) => (
                    <option key={r} value={r}>
                      {WRITE_OFF_LABEL[r]}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Notiz" error={errors.note}>
              {(id) => (
                <Input id={id} value={writeOffNote} maxLength={200} onChange={(e) => setWriteOffNote(e.target.value)} />
              )}
            </Field>
          </div>
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={bookRest.isPending}>
              Ausbuchen
            </Button>
            <Button variant="ghost" onClick={() => setWriteOff(null)}>
              Abbrechen
            </Button>
          </div>
        </form>
      )}
      {!(canPay && accepts) && <ErrorBox message={message} />}
    </Card>
  );
}
