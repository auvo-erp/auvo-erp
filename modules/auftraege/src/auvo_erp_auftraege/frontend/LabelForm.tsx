// Label über Sendcloud kaufen (seit 0.90): Empfänger und Paket prüfen, Preis holen, bestätigen.
import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, formatMoney, fromInput, http, Input, orNull } from "@auvo/core";

import { type LabelNeed, type LabelQuote, type OrderShipments, type Recipient, type ShippingMethod, useAuftraegeMutation } from "./api";

type Props = {
  orderId: string;
  documentId: string;
  method: ShippingMethod;
  recipient: Recipient | null;
  shippedOn: string;
  note: string | null;
  onClose: () => void;
};
const EMPTY: Recipient = { name: "", contact: null, street: "", extra: null, postal_code: "", city: "", email: null, phone: null };
const SIDES = [
  ["length", "Länge (cm)"],
  ["width", "Breite (cm)"],
  ["height", "Höhe (cm)"],
] as const;

export function LabelForm({ orderId, documentId, method, recipient, shippedOn, note, onClose }: Props) {
  const [to, setTo] = useState<Recipient>(recipient ?? EMPTY);
  const [parcel, setParcel] = useState({ weight: "", length: "", width: "", height: "" });
  // Preis gilt nur für genau diese Angaben: Jede Änderung verwirft ihn
  const [quote, setQuote] = useState<LabelQuote | null>(null);
  const [needs, setNeeds] = useState<LabelNeed[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const base = `/api/auftraege/orders/${orderId}/shipments`;
  const ask = useAuftraegeMutation((body: unknown) => http.post<LabelQuote>(`${base}/quote`, body));
  const buy = useAuftraegeMutation((body: unknown) => http.post<OrderShipments>(`${base}/label`, body));
  const busy = ask.isPending || buy.isPending;

  const body = () => ({
    document_id: documentId,
    method_id: method.id,
    recipient: to,
    weight: fromInput(parcel.weight),
    length: fromInput(parcel.length),
    width: fromInput(parcel.width),
    height: fromInput(parcel.height),
  });
  const missing = needs.some((n) => {
    if (n === "to_email") return !to.email;
    if (n === "to_telephone") return !to.phone;
    return !parcel[n];
  });

  async function run(fn: () => Promise<unknown>) {
    setErrors({});
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setQuote(null);
      setErrors(err.fields);
      setMessage(err.message);
    }
  }
  const price = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const result = await ask.mutateAsync(body());
      setNeeds(result.needs);
      setQuote(result);
    });
  };
  const purchase = () =>
    run(async () => {
      if (!quote) return;
      await buy.mutateAsync({ ...body(), purchase_id: quote.purchase_id, price: quote.price, shipped_on: shippedOn || null, note });
      onClose();
    });

  const line = (key: keyof Recipient, label: string, max: number, hint?: string) => (
    <Field label={label} error={errors[`recipient.${key}`]} hint={hint}>
      {(id) => (
        <Input
          id={id}
          value={to[key] ?? ""}
          maxLength={max}
          disabled={busy}
          onChange={(e) => {
            const text = e.target.value;
            setQuote(null);
            setTo({ ...to, [key]: ["name", "street", "postal_code", "city"].includes(key) ? text : orNull(text) && text });
          }}
        />
      )}
    </Field>
  );
  const number = (key: keyof typeof parcel, label: string) => (
    <Field key={key} label={label} error={errors[key]}>
      {(id) => (
        <Input
          id={id}
          inputMode="decimal"
          value={parcel[key]}
          disabled={busy}
          onChange={(e) => {
            setQuote(null);
            setParcel({ ...parcel, [key]: e.target.value });
          }}
        />
      )}
    </Field>
  );

  return (
    <form onSubmit={price} aria-label="Label kaufen" className="flex flex-col gap-3" noValidate>
      {!recipient && <p className="m-0 text-warn-text">Die Lieferanschrift ließ sich nicht aufteilen. Bitte hier eintragen (nur Deutschland).</p>}
      <div className="grid grid-cols-1 items-start gap-3 md:grid-cols-3">
        {line("name", "Empfänger", 100)}
        {line("contact", "Ansprechpartner", 100)}
        {line("street", "Straße und Hausnummer", 150)}
        {line("extra", "Adresszusatz", 150)}
        {line("postal_code", "PLZ", 5)}
        {line("city", "Ort", 100)}
        {needs.includes("to_email") && line("email", "E-Mail", 255, "verlangt der Paketdienst")}
        {needs.includes("to_telephone") && line("phone", "Telefon", 40, "verlangt der Paketdienst")}
        {number("weight", "Gewicht (kg)")}
        {SIDES.map(([key, label]) => number(key, label))}
      </div>
      <p className="m-0 text-[12.5px] text-muted">Anschrift und Gewicht gehen an Sendcloud. Maße sind nur nötig, wenn der Paketdienst sie verlangt.</p>
      <ErrorBox message={message} />
      {quote && (
        <div role="status" className="border border-line bg-card px-3 py-2">
          {quote.price === null ? (
            <>Im Sendcloud-Konto ist für diese Versandart kein Preis hinterlegt. Es gilt der Preis deines Vertrags.</>
          ) : (
            <>
              <span className="font-semibold">{formatMoney(quote.price)}</span> netto
              {Number(quote.price) > 0 && `, ${formatMoney(quote.price_gross ?? "0")} mit 19 % Umsatzsteuer`}
            </>
          )}
          {Number(quote.surcharges) > 0 && (
            <span className="block text-[12.5px] text-muted">Dazu können Zuschläge kommen, geschätzt {formatMoney(quote.surcharges)} netto.</span>
          )}
        </div>
      )}
      {quote && missing && <p className="m-0 text-warn-text">Der Paketdienst verlangt noch Angaben. Bitte ergänzen und den Preis neu abfragen.</p>}
      <div className="flex flex-wrap gap-2">
        {quote && !missing ? (
          <Button variant="primary" onClick={() => void purchase()} disabled={busy}>
            {buy.isPending ? "Kauft …" : "Label jetzt kaufen"}
          </Button>
        ) : (
          <Button type="submit" variant="primary" disabled={busy || !parcel.weight.trim()}>
            {ask.isPending ? "Fragt …" : "Preis abfragen"}
          </Button>
        )}
        <Button variant="ghost" onClick={onClose} disabled={buy.isPending}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
