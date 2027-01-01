// Wege einer offenen Buchung (seit 0.4): Eingangsrechnungen, erfasste Zahlungen, ohne Beleg, Umbuchung.
import { useState } from "react";

import {
  Button,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  Input,
  Link,
  Select,
  useCan,
} from "@auvo/core";

import {
  absAmount,
  counterpartyId,
  distribute,
  type Line,
  METHOD_LABEL,
  paymentLink,
  type PurchaseCandidate,
  sumOf,
  TAX_RATES,
  usePurchaseSearch,
} from "./api";
import { type LedgerAccount, LedgerAccountPicker } from "./LedgerAccountPicker";

export type Run = (path: string, body: unknown, confirm?: string) => Promise<void>;

type PanelProps = { line: Line; run: Run; pending: boolean };

/** Belege der Eingangsrechnungen: Ausgang bezahlt Rechnungen, Eingang erstattet Gutschriften. */
export function PurchasesPanel({ line, run, pending }: PanelProps) {
  const canLearn = useCan("parties.write");
  const s = line.suggestion;
  const incoming = !line.amount.startsWith("-");
  const kind = incoming ? "credit_note" : "invoice";
  const [added, setAdded] = useState<PurchaseCandidate[]>([]);
  const [selected, setSelected] = useState<string[]>(s?.purchase_preselected ?? []);
  const [skonto, setSkonto] = useState(s?.purchase_skonto ?? false);
  const [learn, setLearn] = useState(true);

  const candidates = [...(s?.purchases ?? []), ...added.filter((a) => !s?.purchases.some((c) => c.id === a.id))];
  const chosen = selected.map((id) => candidates.find((c) => c.id === id)).filter((c): c is PurchaseCandidate => !!c);
  const plan = distribute(absAmount(line.amount), chosen);
  const lastRest = plan.allocations.length ? Number(plan.allocations[plan.allocations.length - 1].rest) : 0;
  const noun = incoming ? "Gutschrift" : "Rechnung";
  // Eingangsrechnungen nehmen höchstens den offenen Betrag an: mehr nur mit weiterem Beleg
  const tooMuch =
    lastRest < 0
      ? `Die Buchung ist ${formatMoney(String(-lastRest))} höher als die ausgewählten Belege offen haben. ` +
        "Weiteren Beleg auswählen (z. B. die Mahnung mit der Mahngebühr) oder suchen."
      : null;

  function pay() {
    const allocations = plan.allocations.map((a, i) => ({
      invoice_id: a.invoice_id,
      amount: a.amount,
      skonto_rest: i === plan.allocations.length - 1 && lastRest > 0 && skonto,
    }));
    void run("purchases", { allocations, learn: learn && canLearn });
  }

  return (
    <div className="flex flex-col gap-2">
      {candidates.length === 0 && (
        <p className="m-0 text-muted">Keine passende offene {noun} in den Eingangsrechnungen gefunden.</p>
      )}
      <ul className="m-0 flex list-none flex-col p-0">
        {candidates.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1.5">
            <input
              type="checkbox"
              aria-label={`Beleg ${c.number ?? ""} auswählen`}
              checked={selected.includes(c.id)}
              onChange={(e) => setSelected(e.target.checked ? [...selected, c.id] : selected.filter((x) => x !== c.id))}
              className="size-4 accent-[var(--color-accent)]"
            />
            <Link to={paymentLink("eingangsrechnungen", c.id)} className="font-semibold text-blue">
              {c.number}
            </Link>
            <span className="text-muted">{c.supplier}</span>
            {c.supplier_number && <span className="text-muted">Nr. {c.supplier_number}</span>}
            {c.invoice_date && <span className="text-muted">{formatDate(c.invoice_date)}</span>}
            <span className="ml-auto tabular-nums">offen {formatMoney(c.open)}</span>
            {c.skonto_amount && c.skonto_until && (
              <span className="w-full pl-7 text-[12px] text-faint">
                Skonto {formatMoney(c.skonto_amount)} bis {formatDate(c.skonto_until)}
              </span>
            )}
          </li>
        ))}
      </ul>
      <PurchaseSearch
        kind={kind}
        exclude={candidates.map((c) => c.id)}
        onAdd={(c) => {
          setAdded([...added, c]);
          setSelected([...selected, c.id]);
        }}
      />
      {chosen.length > 0 && (
        <div className="flex flex-col gap-2 border border-line-soft bg-head p-3">
          {plan.allocations.map((a) => (
            <div key={a.invoice_id} className="flex flex-wrap gap-3 text-[13px]">
              <span className="font-semibold">{chosen.find((c) => c.id === a.invoice_id)?.number}</span>
              <span className="tabular-nums">{formatMoney(a.amount)}</span>
              {Number(a.rest) > 0 && <span className="text-muted">Rest {formatMoney(a.rest)}</span>}
              {Number(a.rest) < 0 && <span className="text-warn-text">mehr als offen: {formatMoney(-Number(a.rest))}</span>}
            </div>
          ))}
          <ErrorBox message={plan.error ?? tooMuch} />
          {lastRest > 0 && (
            <Checkbox label="Rest als Skonto ausbuchen" checked={skonto} onChange={(e) => setSkonto(e.target.checked)} />
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" onClick={pay} disabled={!!plan.error || !!tooMuch || pending}>
              Zuordnen
            </Button>
            {counterpartyId(line) && canLearn && (
              <Checkbox
                label={line.counterparty_iban ? "Konto beim Lieferanten speichern" : "PayPal-Adresse dem Lieferanten zuordnen"}
                checked={learn}
                onChange={(e) => setLearn(e.target.checked)}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function PurchaseSearch({
  kind,
  exclude,
  onAdd,
}: {
  kind: PurchaseCandidate["kind"];
  exclude: string[];
  onAdd: (c: PurchaseCandidate) => void;
}) {
  const [q, setQ] = useState("");
  const hits = usePurchaseSearch(q.trim(), kind, q.trim().length >= 2);
  const shown = (hits.data ?? []).filter((h) => !exclude.includes(h.id));
  return (
    <div className="flex flex-col gap-1">
      <Field
        label={kind === "invoice" ? "Weitere offene Eingangsrechnung suchen" : "Weitere offene Gutschrift suchen"}
        hint="Belegnummer, Rechnungsnummer des Lieferanten oder Lieferant"
      >
        {(id) => <Input id={id} value={q} onChange={(e) => setQ(e.target.value)} />}
      </Field>
      {shown.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {shown.map((h) => (
            <li key={h.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1">
              <span className="font-semibold">{h.number}</span>
              <span className="text-muted">{h.supplier}</span>
              {h.supplier_number && <span className="text-muted">Nr. {h.supplier_number}</span>}
              <span className="ml-auto tabular-nums">offen {formatMoney(h.open)}</span>
              <Button
                variant="ghost"
                onClick={() => {
                  onAdd(h);
                  setQ("");
                }}
              >
                Hinzufügen
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Schon erfasste Zahlungen (Rechnungen oder Eingangsrechnungen) der Buchung zuordnen. */
export function PaymentsPanel({ line, run, pending }: PanelProps) {
  const s = line.suggestion;
  const payments = s?.payments ?? [];
  const [ids, setIds] = useState<string[]>(payments.length === 1 ? [payments[0].id] : []);
  const chosen = payments.filter((p) => ids.includes(p.id));
  const modules = new Set(chosen.map((p) => p.module));
  const sum = sumOf(chosen.map((p) => p.amount));

  return (
    <div className="flex flex-col gap-2">
      {payments.length === 0 && (
        <p className="m-0 text-muted">Keine erfasste Zahlung mit gleichem Betrag und passendem Datum.</p>
      )}
      <ul className="m-0 flex list-none flex-col p-0">
        {payments.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1.5">
            <input
              type="checkbox"
              aria-label={`Zahlung vom ${formatDate(p.paid_on)} auswählen`}
              checked={ids.includes(p.id)}
              onChange={(e) => setIds(e.target.checked ? [...ids, p.id] : ids.filter((x) => x !== p.id))}
              className="size-4 accent-[var(--color-accent)]"
            />
            <Link to={paymentLink(p.module, p.invoice_id)} className="font-semibold text-blue">
              {p.invoice_number}
            </Link>
            <span className="text-muted">{p.party_name}</span>
            <span className="text-muted">
              {formatDate(p.paid_on)} · {METHOD_LABEL[p.method] ?? p.method}
            </span>
            <span className="ml-auto tabular-nums">{formatMoney(p.amount)}</span>
          </li>
        ))}
      </ul>
      {payments.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="primary"
            disabled={sum !== absAmount(line.amount) || modules.size !== 1 || pending}
            onClick={() => run("match", { payment_ids: ids, module: [...modules][0] })}
          >
            Zuordnen
          </Button>
          <span className="text-muted">Keine neue Zahlung, nur der Bezug zum Kontoauszug.</span>
        </div>
      )}
    </div>
  );
}

/** Ohne Beleg: mit dem Modul Buchhaltung auf ein Konto (mit Steuersatz und Regel), sonst mit Notiz. */
export function OtherPanel({ line, run, pending, konten }: PanelProps & { konten: boolean }) {
  const s = line.suggestion;
  const [account, setAccount] = useState<LedgerAccount | null>(
    s?.account ? { number: s.account, label: s.account_label ?? "" } : null,
  );
  const [taxRate, setTaxRate] = useState(s?.tax_rate ? String(Number(s.tax_rate)) : "");
  const [note, setNote] = useState("");
  const [rule, setRule] = useState(false);
  const ready = konten ? !!account : !!note.trim();

  function book() {
    void run("other", {
      note: note.trim() || null,
      account: konten ? account?.number : null,
      tax_rate: konten && account && taxRate ? taxRate : null,
      rule: konten && rule,
    });
  }

  return (
    <div className="flex flex-col gap-3">
      {konten && (
        <div className="grid items-start gap-3 md:grid-cols-[1fr_160px]">
          <Field label="Konto" hint="z. B. 4970 Gebühren, 4360 Versicherung, 1800 Entnahme, 1890 Einlage">
            {() => <LedgerAccountPicker value={account} onChange={setAccount} name="Konto der Buchung" />}
          </Field>
          <Field label="Steuer im Betrag" hint="Nur mit Beleg abziehbar">
            {(id) => (
              <Select id={id} value={taxRate} onChange={(e) => setTaxRate(e.target.value)} disabled={!account}>
                <option value="">ohne</option>
                {TAX_RATES.map((r) => (
                  <option key={r} value={r}>
                    {r} %
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      )}
      <div className="flex flex-wrap items-start gap-3">
        <Field
          label={konten ? "Notiz (optional)" : "Notiz"}
          hint={konten ? undefined : "z. B. Vorauszahlung, Erstattung"}
          className="min-w-[260px] flex-1"
        >
          {(id) => <Input id={id} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={!ready || pending} onClick={book}>
          {konten ? "Kontieren" : "Erledigen"}
        </Button>
        {konten && counterpartyId(line) && (
          <Checkbox label="Für dieses Gegenkonto merken" checked={rule} onChange={(e) => setRule(e.target.checked)} />
        )}
      </div>
    </div>
  );
}

/** Umbuchung zwischen eigenen Konten: Gegenbuchung wählen, beide werden erledigt. */
export function TransferPanel({ line, run, pending }: PanelProps) {
  const transfers = line.suggestion?.transfers ?? [];
  const [chosen, setChosen] = useState(transfers.length === 1 ? transfers[0].id : "");
  return (
    <div className="flex flex-col gap-2">
      <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
        <legend className="mb-1 text-muted">Gegenbuchung auf dem anderen Konto</legend>
        {transfers.map((t) => (
          <label key={t.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1.5">
            <input
              type="radio"
              name={`transfer-${line.id}`}
              checked={chosen === t.id}
              onChange={() => setChosen(t.id)}
              className="size-4 accent-[var(--color-accent)]"
            />
            <span className="font-semibold">{t.account_name}</span>
            <span className="text-muted">{formatDate(t.booking_date)}</span>
            {t.counterparty_name && <span className="text-muted">{t.counterparty_name}</span>}
            <span className="ml-auto tabular-nums">{formatMoney(t.amount)}</span>
          </label>
        ))}
      </fieldset>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={!chosen || pending} onClick={() => run("transfer", { line_id: chosen })}>
          Als Umbuchung erledigen
        </Button>
        <span className="text-muted">Geldtransit: erscheint nicht in der EÜR.</span>
      </div>
    </div>
  );
}

