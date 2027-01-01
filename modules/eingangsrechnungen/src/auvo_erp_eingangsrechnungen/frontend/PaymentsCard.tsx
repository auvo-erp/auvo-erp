import { Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  FieldAction,
  formatDate,
  formatMoney,
  fromInput,
  http,
  IconButton,
  Input,
  Link,
  Select,
  toInput,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  BASE,
  type Invoice,
  MANUAL_METHODS,
  METHOD_LABEL,
  openAmount,
  type PaymentMethod,
  SOURCE_LABEL,
  today,
  useCreditTargets,
  useEiMutation,
} from "./api";

/** Zahlungen eines gebuchten Belegs; bei Gutschriften die Verrechnung mit einer Rechnung. */
export function PaymentsCard({ invoice }: { invoice: Invoice }) {
  const canPay = useCan("eingangsrechnungen.pay");
  const dialog = useDialog();
  const open = openAmount(invoice);
  const isCredit = invoice.kind === "credit_note";
  const skontoNow = !isCredit && invoice.skonto_until && invoice.skonto_until >= today() && Number(invoice.paid_amount) === 0;
  const [paidOn, setPaidOn] = useState(today);
  const [amount, setAmount] = useState(() =>
    open > 0 ? toInput((skontoNow ? open - Number(invoice.skonto_amount) : open).toFixed(2)) : "",
  );
  const [method, setMethod] = useState<PaymentMethod>("transfer");
  const [note, setNote] = useState("");
  const [target, setTarget] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const base = `${BASE}/invoices/${invoice.id}`;
  const add = useEiMutation((body: unknown) => http.post<Invoice>(`${base}/payments`, body));
  const remove = useEiMutation((id: string) => http.del<Invoice>(`${base}/payments/${id}`));
  const offset = useEiMutation((body: unknown) => http.post<Invoice>(`${base}/offset`, body));
  const targets = useCreditTargets(invoice.id, isCredit && open > 0 && canPay);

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
      const inv = await add.mutateAsync({ paid_on: paidOn, amount: fromInput(amount), method, note: note.trim() || null });
      const rest = openAmount(inv);
      setAmount(rest > 0 ? toInput(rest.toFixed(2)) : "");
      setNote("");
      setMethod("transfer");
    } catch (err) {
      fail(err);
    }
  }

  async function del(id: string, source: string | null) {
    const origin = source ? ` Sie stammt aus: ${SOURCE_LABEL[source] ?? source}; die Buchung dort ist danach wieder offen.` : "";
    const ok = await dialog.confirm({
      title: "Zahlung entfernen?",
      message: origin.trim() || undefined,
      confirmLabel: "Entfernen",
      danger: true,
    });
    if (!ok) return;
    try {
      await remove.mutateAsync(id);
    } catch (err) {
      fail(err);
    }
  }

  return (
    <Card>
      <CardTitle
        title={isCredit ? "Erstattung und Verrechnung" : "Zahlungen"}
        sub={
          invoice.status === "cancelled"
            ? "Storniert"
            : open > 0
              ? `offen ${formatMoney(open)}${skontoNow ? ` · mit Skonto ${formatMoney(open - Number(invoice.skonto_amount))} bis ${formatDate(invoice.skonto_until)}` : ""}`
              : "vollständig bezahlt"
        }
      />
      {invoice.payments.length > 0 && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {invoice.payments.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
              <span className="min-w-[90px]">{formatDate(p.paid_on)}</span>
              <span className="text-muted">
                {METHOD_LABEL[p.method]}
                {p.related_invoice_id && (
                  <>
                    {" "}
                    mit <Link to={`/eingangsrechnungen/${p.related_invoice_id}`}>anderem Beleg</Link>
                  </>
                )}
                {p.source && ` · ${SOURCE_LABEL[p.source] ?? p.source}`}
                {p.note && ` · ${p.note}`}
              </span>
              <span className="ml-auto tabular-nums">{formatMoney(p.amount)}</span>
              {canPay && (
                <IconButton label={`Zahlung vom ${formatDate(p.paid_on)} entfernen`} onClick={() => del(p.id, p.source)}>
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              )}
            </li>
          ))}
        </ul>
      )}
      {canPay && open > 0 && (
        <form onSubmit={submit} aria-label="Zahlung erfassen" className="mt-3 flex flex-wrap items-start gap-2">
          <Field label="Datum" error={errors.paid_on} className="w-[150px]">
            {(fid) => <Input id={fid} type="date" value={paidOn} onChange={(e) => setPaidOn(e.target.value)} />}
          </Field>
          <Field label="Betrag" error={errors.amount} className="w-[130px]">
            {(fid) => <Input id={fid} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}
          </Field>
          <Field label="Art" error={errors.method} className="w-[150px]">
            {(fid) => (
              <Select id={fid} value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod)}>
                {MANUAL_METHODS.map((m) => (
                  <option key={m} value={m}>
                    {METHOD_LABEL[m]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Notiz" error={errors.note} className="min-w-[160px] flex-1">
            {(fid) => <Input id={fid} value={note} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          <FieldAction>
            <Button type="submit" variant="primary" disabled={add.isPending}>
              Erfassen
            </Button>
          </FieldAction>
        </form>
      )}
      {skontoNow && canPay && open > 0 && (
        <p className="mt-2 mb-0 text-[12.5px] text-muted">
          Mit Skonto zahlen: Überweisung über den gekürzten Betrag erfassen, danach den Rest als „Skonto-Abzug“.
        </p>
      )}
      {isCredit && canPay && open > 0 && !!targets.data?.length && (
        <form
          aria-label="Mit Rechnung verrechnen"
          className="mt-3 flex flex-wrap items-start gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await offset.mutateAsync({ invoice_id: target });
              setTarget("");
            } catch (err) {
              fail(err);
            }
          }}
        >
          <Field label="Mit offener Rechnung verrechnen" className="min-w-[260px] flex-1">
            {(fid) => (
              <Select id={fid} value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">Rechnung wählen …</option>
                {targets.data.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.number} · {t.supplier_number ?? "ohne Nr."} · {formatDate(t.invoice_date)} · offen {formatMoney(t.open_amount)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <FieldAction>
            <Button type="submit" disabled={!target || offset.isPending}>
              Verrechnen
            </Button>
          </FieldAction>
        </form>
      )}
      <ErrorBox message={message && !Object.keys(errors).length ? message : null} />
    </Card>
  );
}
