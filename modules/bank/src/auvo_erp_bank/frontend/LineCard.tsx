import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  Input,
  Link,
  Segmented,
  Select,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  counterpartyId,
  distribute,
  initialMode,
  type InvoiceCandidate,
  type Line,
  type Mode,
  modesFor,
  REASON_LABEL,
  useBankMutation,
  useInvoiceSearch,
  useOptional,
  type WriteOffReason,
} from "./api";
import { OtherPanel, PaymentsPanel, PurchasesPanel, type Run, TransferPanel } from "./Panels";

const MODE_LABEL: Record<Mode, (line: Line) => string> = {
  invoices: () => "Rechnung bezahlen",
  purchases: (line) => (line.amount.startsWith("-") ? "Eingangsrechnung bezahlen" : "Gutschrift erstattet"),
  payments: (line) => `Erfasste Zahlung${line.suggestion?.payments.length ? ` (${line.suggestion.payments.length})` : ""}`,
  other: () => "Ohne Beleg",
  transfer: () => "Umbuchung",
};

/**
 * Eine offene Buchung mit Vorschlag. Eingänge: Rechnungen bezahlen, Gutschriften der Eingangsrechnungen;
 * Ausgänge (seit 0.4): Eingangsrechnungen bezahlen; beide: erfasste Zahlung, ohne Beleg (Konto), Umbuchung,
 * privat.
 */
export function LineCard({ line }: { line: Line }) {
  const canImport = useCan("bank.import");
  const dialog = useDialog();
  const opt = useOptional();
  const s = line.suggestion;
  const incoming = !line.amount.startsWith("-");
  const modes = modesFor(line, opt);
  const [mode, setMode] = useState<Mode>(() => initialMode(line, opt));
  const [privateRule, setPrivateRule] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const act = useBankMutation(({ path, body }: { path: string; body: unknown }) => http.post(`/api/bank/lines/${line.id}/${path}`, body));
  const shown = modes.includes(mode) ? mode : modes[0];

  async function run(path: string, body: unknown, confirm?: string) {
    if (confirm && !(await dialog.confirm({ title: confirm }))) return;
    setMessage(null);
    try {
      await act.mutateAsync({ path, body });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  const props = { line, run, pending: act.isPending };
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold">
            {line.counterparty_name || "ohne Namen"}
            {counterpartyId(line) && <span className="font-normal text-muted"> · {counterpartyId(line)}</span>}
          </div>
          <div className="break-words text-muted">{line.remittance || line.info || "ohne Verwendungszweck"}</div>
          <div className="text-[12px] text-faint">
            {formatDate(line.booking_date)} · {line.account_name} · {incoming ? "Eingang" : "Ausgang"}
            {s && s.reasons.length > 0 && ` · erkannt: ${s.reasons.map((r) => REASON_LABEL[r] ?? r).join(", ")}`}
          </div>
        </div>
        <div className={`text-lg font-semibold tabular-nums ${incoming ? "text-good-text" : ""}`}>{formatMoney(line.amount)}</div>
      </div>

      {canImport && (
        <>
          <Segmented<Mode>
            label="Zuordnung"
            value={shown}
            onChange={setMode}
            options={modes.map((m) => ({ value: m, label: MODE_LABEL[m](line) }))}
          />

          {shown === "invoices" && <InvoicesPanel line={line} run={run} pending={act.isPending} />}
          {shown === "purchases" && <PurchasesPanel {...props} />}
          {shown === "payments" && <PaymentsPanel {...props} />}
          {shown === "other" && <OtherPanel {...props} konten={opt.konten} />}
          {shown === "transfer" && <TransferPanel {...props} />}

          <div className="flex flex-wrap items-center gap-3 border-t border-line-soft pt-3">
            <Button
              variant="ghost"
              disabled={act.isPending}
              onClick={() =>
                run(
                  "private",
                  { rule: privateRule },
                  "Als privat markieren? Der Inhalt der Buchung wird gelöscht, nur eine Prüfsumme bleibt.",
                )
              }
            >
              Privat
            </Button>
            {counterpartyId(line) && (
              <Checkbox
                label={line.counterparty_iban ? "Konto als privat merken" : "PayPal-Adresse als privat merken"}
                checked={privateRule}
                onChange={(e) => setPrivateRule(e.target.checked)}
              />
            )}
          </div>
          <ErrorBox message={message} />
        </>
      )}
    </Card>
  );
}

/** Rechnungen (Modul Rechnungen) mit einem Eingang bezahlen, Rest offen lassen oder ausbuchen. */
function InvoicesPanel({ line, run, pending }: { line: Line; run: Run; pending: boolean }) {
  // IBAN beim Kunden speichern ändert den Kundenstamm (seit 0.2)
  const canLearn = useCan("parties.write");
  const s = line.suggestion;
  const [added, setAdded] = useState<InvoiceCandidate[]>([]);
  const [selected, setSelected] = useState<string[]>(s?.preselected ?? []);
  const [writeOff, setWriteOff] = useState<WriteOffReason | "">(s?.skonto ? "skonto" : "");
  const [learn, setLearn] = useState(true);

  const candidates = [...(s?.invoices ?? []), ...added.filter((a) => !s?.invoices.some((c) => c.id === a.id))];
  const chosen = selected.map((id) => candidates.find((c) => c.id === id)).filter((c): c is InvoiceCandidate => !!c);
  const plan = distribute(line.amount, chosen);
  const lastRest = plan.allocations.length ? Number(plan.allocations[plan.allocations.length - 1].rest) : 0;

  function payInvoices() {
    const allocations = plan.allocations.map((a, i) => ({
      invoice_id: a.invoice_id,
      amount: a.amount,
      write_off_rest: i === plan.allocations.length - 1 && lastRest > 0 && writeOff ? writeOff : null,
    }));
    void run("invoices", { allocations, learn: learn && canLearn });
  }

  function toggle(id: string, on: boolean) {
    setSelected(on ? [...selected, id] : selected.filter((x) => x !== id));
  }

  return (
    <div className="flex flex-col gap-2">
      {s?.shared_iban && (
        <p className="m-0 text-[12.5px] text-muted">Das Konto gehört mehreren Kunden; bitte die passende Rechnung auswählen.</p>
      )}
      {s?.by_name && (
        <p className="m-0 text-[12.5px] text-muted">
          Nur über den Namen erkannt; bei einem gemischt genutzten Konto kann es auch privat sein.
        </p>
      )}
      {candidates.length === 0 && <p className="m-0 text-muted">Keine passende offene Rechnung gefunden.</p>}
      <ul className="m-0 flex list-none flex-col p-0">
        {candidates.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1.5">
            <input
              type="checkbox"
              aria-label={`Rechnung ${c.number ?? ""} auswählen`}
              checked={selected.includes(c.id)}
              onChange={(e) => toggle(c.id, e.target.checked)}
              className="size-4 accent-[var(--color-accent)]"
            />
            <Link to={`/rechnungen/${c.id}`} className="font-semibold text-blue">
              {c.number}
            </Link>
            <span className="text-muted">{c.party_name}</span>
            <span className="text-muted">{formatDate(c.invoice_date)}</span>
            <span className="ml-auto tabular-nums">offen {formatMoney(c.open)}</span>
            {c.skonto_amount && c.skonto_until && (
              <span className="w-full pl-7 text-[12px] text-faint">
                Skonto {formatMoney(c.skonto_amount)} bis {formatDate(c.skonto_until)}
              </span>
            )}
          </li>
        ))}
      </ul>
      <InvoiceSearch
        onAdd={(c) => {
          setAdded([...added, c]);
          setSelected([...selected, c.id]);
        }}
        exclude={candidates.map((c) => c.id)}
      />
      {chosen.length > 0 && (
        <div className="flex flex-col gap-2 border border-line-soft bg-head p-3">
          {plan.allocations.map((a) => (
            <div key={a.invoice_id} className="flex flex-wrap gap-3 text-[13px]">
              <span className="font-semibold">{chosen.find((c) => c.id === a.invoice_id)?.number}</span>
              <span className="tabular-nums">{formatMoney(a.amount)}</span>
              {Number(a.rest) > 0 && <span className="text-muted">Rest {formatMoney(a.rest)}</span>}
              {Number(a.rest) < 0 && <span className="text-warn-text">Überzahlung {formatMoney(-Number(a.rest))}</span>}
            </div>
          ))}
          <ErrorBox message={plan.error} />
          <div className="flex flex-wrap items-start gap-3">
            {lastRest > 0 && (
              <Field label="Rest" className="w-[220px]">
                {(id) => (
                  <Select id={id} value={writeOff} onChange={(e) => setWriteOff(e.target.value as WriteOffReason | "")}>
                    <option value="">offen lassen</option>
                    <option value="skonto">als Skonto ausbuchen</option>
                    <option value="bad_debt">als Forderungsausfall ausbuchen</option>
                  </Select>
                )}
              </Field>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" onClick={payInvoices} disabled={!!plan.error || pending}>
              Zuordnen
            </Button>
            {counterpartyId(line) && canLearn && (
              <Checkbox
                label={line.counterparty_iban ? "Konto beim Kunden speichern" : "PayPal-Adresse dem Kunden zuordnen"}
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

function InvoiceSearch({ onAdd, exclude }: { onAdd: (c: InvoiceCandidate) => void; exclude: string[] }) {
  const [q, setQ] = useState("");
  const hits = useInvoiceSearch(q.trim(), q.trim().length >= 2);
  const shown = (hits.data ?? []).filter((h) => !exclude.includes(h.id));
  return (
    <div className="flex flex-col gap-1">
      <Field label="Weitere offene Rechnung suchen" hint="Nummer oder Kunde">
        {(id) => <Input id={id} value={q} onChange={(e) => setQ(e.target.value)} />}
      </Field>
      {shown.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {shown.map((h) => (
            <li key={h.id} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-1">
              <span className="font-semibold">{h.number}</span>
              <span className="text-muted">{h.party_name}</span>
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
