import { FileText, PackageMinus, Undo2 } from "lucide-react";
import { useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  fromInput,
  Input,
  saveBlob,
  StatTile,
  toInput,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  bookStock,
  type ClosingDay,
  type ClosingView,
  closingBlob,
  errorText,
  type Market,
  saveClosing,
  undoStock,
  useClosing,
  useMarketMutation,
} from "./api";
import { Hint } from "./Hint";

/** Abschluss: Kasse je Tag, Abbuchung vom Lager, Ergebnis des Markts. */
export function Closing({ market }: { market: Market }) {
  const canWrite = useCan("maerkte.write");
  const { data, error, isLoading } = useClosing(market.id);
  if (isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (!data) return <ErrorBox message={error?.message ?? "Abschluss nicht verfügbar"} />;
  return (
    <div className="flex flex-col gap-4">
      <Result result={data.result} />
      <Card className="flex flex-col gap-3">
        <CardTitle
          title="Kasse je Tag"
          sub="Abends das Bargeld zählen und eintragen. Das ERP rechnet aus, was in der Kasse sein müsste."
        />
        <ul className="m-0 list-none p-0">
          {data.days.map((d, i) => (
            <Day
              key={`${d.day}|${d.saved?.counted}`}
              market={market}
              day={d}
              previous={i > 0 ? (data.days[i - 1].saved?.counted ?? null) : null}
              canWrite={canWrite}
            />
          ))}
        </ul>
      </Card>
      <Stock market={market} stock={data.stock} canWrite={canWrite} />
      <Card className="flex flex-col gap-2">
        <CardTitle title="Buchhaltung" />
        <p className="m-0 text-[13px] text-muted">
          Umsatz und Gebühren stehen von selbst in der EÜR. Zahlt PayPal den Kartenumsatz aus oder zahlst du Bargeld auf dein Konto ein, erledige die
          Buchung im Modul Bank mit dem Konto 1360 „Geldtransit“, sonst zählt das Geld doppelt. Die Standgebühr erfasst du wie jede andere Rechnung.
        </p>
      </Card>
    </div>
  );
}

function Result({ result: r }: { result: ClosingView["result"] }) {
  const gaps = [
    r.fees_missing > 0 && `Gebühr zu ${r.fees_missing} Kartenzahlungen noch nicht bekannt, bitte später noch einmal holen`,
    r.without_item > 0 && `${r.without_item} verkaufte Positionen ohne Artikel, also ohne Wareneinsatz`,
    r.without_price > 0 && `${r.without_price} Artikel ohne Einkaufspreis`,
  ].filter(Boolean);
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Ergebnis" sub={r.small_business ? "Alle Beträge brutto (Kleinunternehmer)" : "Ohne Umsatzsteuer"} />
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
        <StatTile label="Umsatz" value={formatMoney(r.revenue)} hint={Number(r.deposits) ? `ohne ${formatMoney(r.deposits)} Anzahlungen` : undefined} />
        <StatTile label="Wareneinsatz" value={formatMoney(r.goods)} hint="laut Einkaufspreis" />
        <StatTile label="Gebühren" value={formatMoney(r.fees)} hint="PayPal POS" />
        <StatTile label="Standgebühr" value={formatMoney(r.booth_fee)} />
        <StatTile label="Gewinn" value={formatMoney(r.profit)} />
      </div>
      {gaps.length > 0 && <p className="m-0 text-[12.5px] text-muted">Noch unvollständig: {gaps.join("; ")}.</p>}
    </Card>
  );
}

function Day({ market, day, previous, canWrite }: { market: Market; day: ClosingDay; previous: string | null; canWrite: boolean }) {
  const saved = day.saved;
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const stale = saved !== null && Number(saved.cash_sales) !== Number(day.cash_sales);

  async function print() {
    setMessage(null);
    try {
      saveBlob(await closingBlob(market.id, day.day), `Kassenbericht ${day.day}.pdf`);
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <b>{formatDate(day.day)}</b>
          <div className="text-[12.5px] text-muted">
            bar verkauft {formatMoney(day.cash_sales)}
            {saved && ` · gezählt ${formatMoney(saved.counted)} von ${formatMoney(saved.expected)}`}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {saved &&
            (Number(saved.difference) === 0 ? (
              <Badge tone="good">stimmt</Badge>
            ) : (
              <Badge tone="warn">Differenz {formatMoney(saved.difference)}</Badge>
            ))}
          {saved && (
            <Button onClick={() => void print()}>
              <FileText size={15} aria-hidden="true" /> Kassenbericht
            </Button>
          )}
          {canWrite && !open && <Button onClick={() => setOpen(true)}>{saved ? "Ändern" : "Kasse zählen"}</Button>}
        </div>
      </div>
      {stale && <Hint tone="warn">Seit dem Speichern sind Barverkäufe dazugekommen. Bitte öffnen und neu speichern.</Hint>}
      <ErrorBox message={message} />
      {open && <DayForm market={market} day={day} previous={previous} onClose={() => setOpen(false)} />}
    </li>
  );
}

function DayForm({ market, day, previous, onClose }: { market: Market; day: ClosingDay; previous: string | null; onClose: () => void }) {
  const s = day.saved;
  const [opening, setOpening] = useState(toInput(s?.opening ?? previous));
  const [paidIn, setPaidIn] = useState(toInput(s?.paid_in ?? null));
  const [paidOut, setPaidOut] = useState(toInput(s?.paid_out ?? null));
  const [counted, setCounted] = useState(toInput(s?.counted ?? null));
  const [note, setNote] = useState(s?.note ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const save = useMarketMutation(saveClosing);

  const values = { opening: fromInput(opening) ?? "0", paid_in: fromInput(paidIn) ?? "0", paid_out: fromInput(paidOut) ?? "0" };
  const valid = Object.values(values).every((v) => Number(v) >= 0);
  const expected = Number(values.opening) + Number(day.cash_sales) + Number(values.paid_in) - Number(values.paid_out);
  const amount = fromInput(counted);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setMessage(null);
    if (!valid || amount === null || !(Number(amount) >= 0)) {
      setMessage("Bitte die Beträge als Zahl eingeben, mindestens das gezählte Geld.");
      return;
    }
    try {
      await save.mutateAsync({ id: market.id, day: day.day, body: { ...values, counted: amount, note: note.trim() || null } });
      onClose();
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  return (
    <form className="flex flex-col gap-3" onSubmit={(e) => void submit(e)}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Wechselgeld am Anfang (€)">
          {(id) => <Input id={id} inputMode="decimal" value={opening} onChange={(e) => setOpening(e.target.value)} />}
        </Field>
        <Field label="Dazugelegt (€)">{(id) => <Input id={id} inputMode="decimal" value={paidIn} onChange={(e) => setPaidIn(e.target.value)} />}</Field>
        <Field label="Herausgenommen (€)">
          {(id) => <Input id={id} inputMode="decimal" value={paidOut} onChange={(e) => setPaidOut(e.target.value)} />}
        </Field>
        <Field label="Gezählt am Abend (€)">
          {(id) => <Input id={id} inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)} />}
        </Field>
      </div>
      <Field label="Notiz">{(id) => <Input id={id} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}</Field>
      {valid && (
        <p className="m-0 text-muted">
          In der Kasse müssten {formatMoney(expected)} sein
          {amount !== null && Number(amount) >= 0 && `, Differenz ${formatMoney(Number(amount) - expected)}`}.
        </p>
      )}
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Speichern
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

function Stock({ market, stock, canWrite }: { market: Market; stock: ClosingView["stock"]; canWrite: boolean }) {
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);
  const book = useMarketMutation(bookStock);
  const undo = useMarketMutation(undoStock);
  if (!stock.active) return null;

  async function run(action: () => Promise<unknown>) {
    setMessage(null);
    try {
      await action();
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  async function takeBack() {
    const ok = await dialog.confirm({
      title: "Abbuchung zurücknehmen?",
      message: "Die verkauften Artikel kommen wieder in den Bestand. Danach kannst du Zuordnungen ändern und neu abbuchen.",
      confirmLabel: "Zurücknehmen",
    });
    if (ok) await run(() => undo.mutateAsync(market.id));
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Lager" sub="Verkaufte Artikel vom Bestand abbuchen, Erstattungen kommen zurück." />
      <p className="m-0">
        {stock.pending > 0
          ? `${stock.pending} ${stock.pending === 1 ? "Position ist" : "Positionen sind"} noch abzubuchen.`
          : stock.booked > 0
            ? "Alles abgebucht."
            : "Noch keine Verkäufe mit Artikel."}
      </p>
      <ErrorBox message={message} />
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          {stock.pending > 0 && (
            <Button variant="primary" disabled={book.isPending} onClick={() => void run(() => book.mutateAsync(market.id))}>
              <PackageMinus size={15} aria-hidden="true" /> Vom Lager abbuchen
            </Button>
          )}
          {stock.booked > 0 && (
            <Button disabled={undo.isPending} onClick={() => void takeBack()}>
              <Undo2 size={15} aria-hidden="true" /> Abbuchung zurücknehmen
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}
