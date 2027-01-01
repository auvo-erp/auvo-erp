// Überweisung vorbereiten (seit 0.56): Vorschau, GiroCode und Vermerke; genutzt an der
// Eingangsrechnung und auf der Seite „Überweisungen“ (Finanzen).
import { Copy, Landmark, QrCode, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Link,
  ModuleSlot,
  Select,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  BASE,
  formatIban,
  type Invoice,
  type OrderState,
  type Transfer,
  type TransferInput,
  type TransferNote,
  type TransferPreview,
  useEiMutation,
  useTransfer,
  useTransferPreview,
} from "./api";

function copy(text: string) {
  void navigator.clipboard?.writeText(text);
}

function Row({ label, value, copyValue }: { label: string; value: string; copyValue?: string }) {
  return (
    <div className="contents">
      <dt className="text-muted">{label}</dt>
      <dd className="m-0 flex items-start gap-1 break-words">
        <span className="min-w-0 flex-1">{value}</span>
        {copyValue !== undefined && (
          <IconButton label={`${label} kopieren`} onClick={() => copy(copyValue)}>
            <Copy size={14} aria-hidden="true" />
          </IconButton>
        )}
      </dd>
    </div>
  );
}

/** Stand einer über FinTS gesendeten Überweisung */
export function OrderBadge({ state }: { state?: OrderState }) {
  if (state === "accepted") return <Badge tone="good">über FinTS überwiesen</Badge>;
  if (state === "pending") return <Badge tone="warn">FinTS: läuft oder unklar</Badge>;
  return null;
}

/** GiroCode mit den Angaben zum Abtippen oder Kopieren, dazu Senden über FinTS (Modul Bank). */
export function TransferQr({ transfer, onClose }: { transfer: Transfer; onClose?: () => void }) {
  // nach dem Senden ändert sich der Stand: frisch vom Server
  const current = useTransfer(transfer.id).data ?? transfer;
  return (
    <div className="flex flex-col gap-3">
      <TransferCode transfer={current} onClose={onClose} />
      {!current.sepa_msg_id && <ModuleSlot slot="eingangsrechnungen.transfer" id={current.id} fallback={null} />}
    </div>
  );
}

function TransferCode({ transfer, onClose }: { transfer: Transfer; onClose?: () => void }) {
  return (
    <div className="flex flex-wrap items-start gap-4">
      {transfer.qr && (
        <img
          src={transfer.qr}
          alt={`GiroCode: ${formatMoney(transfer.amount)} an ${transfer.recipient}`}
          className="size-[200px] bg-white"
        />
      )}
      <div className="min-w-[240px] flex-1">
        <p className="mt-0 mb-2 text-[12.5px] text-muted">
          {transfer.qr && "In der Banking-App „Scannen“ bzw. „GiroCode“ wählen. "}
          <OrderBadge state={transfer.order_state} /> Vorbereitet am {formatDate(transfer.created_at)}
          {transfer.created_by ? ` von ${transfer.created_by}` : ""}.
        </p>
        <dl className="m-0 grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-1">
          <Row label="Empfänger" value={transfer.recipient} copyValue={transfer.recipient} />
          <Row label="IBAN" value={formatIban(transfer.iban)} copyValue={transfer.iban} />
          {transfer.bic && <Row label="BIC" value={transfer.bic} copyValue={transfer.bic} />}
          <Row label="Betrag" value={formatMoney(transfer.amount)} copyValue={transfer.amount.replace(".", ",")} />
          <Row label="Verwendungszweck" value={transfer.reference} copyValue={transfer.reference} />
          {transfer.invoices.length > 0 && <Row label="Belege" value={transfer.invoices.join(", ")} />}
        </dl>
        {onClose && (
          <Button variant="ghost" className="mt-2" onClick={onClose}>
            Schließen
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * Vorschau für ausgewählte Belege eines Lieferanten: Skonto je Rechnung, Bankverbindung,
 * Hinweise; „QR-Code erzeugen“ legt den Vermerk an und zeigt den GiroCode.
 */
export function TransferPanel({
  input,
  onSkonto,
  onAccount,
  onCreated,
  onClose,
}: {
  input: TransferInput;
  onSkonto: (invoiceId: string, skonto: boolean) => void;
  onAccount: (accountId: string) => void;
  onCreated?: (transfer: Transfer) => void;
  /** nach dem GiroCode „Schließen“ (sonst zurück zur Vorschau) */
  onClose?: () => void;
}) {
  const canPay = useCan("eingangsrechnungen.pay");
  const preview = useTransferPreview(input);
  const create = useEiMutation((body: TransferInput) => http.post<Transfer>(`${BASE}/transfers`, body));
  const [created, setCreated] = useState<Transfer | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const p = preview.data;

  if (created) return <TransferQr transfer={created} onClose={onClose ?? (() => setCreated(null))} />;
  if (preview.error) return <ErrorBox message={preview.error.message} />;
  if (!p) return <p className="m-0 text-muted">Lädt …</p>;

  async function submit() {
    setMessage(null);
    try {
      const t = await create.mutateAsync(input);
      setCreated(t);
      onCreated?.(t);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr className="text-left text-muted">
            <th className="py-1 font-medium">Beleg</th>
            <th className="py-1 text-right font-medium">offen</th>
            <th className="py-1 pl-3 font-medium">Skonto</th>
            <th className="py-1 text-right font-medium">Betrag</th>
          </tr>
        </thead>
        <tbody>
          {p.lines.map((ln) => (
            <tr key={ln.invoice_id} className="border-t border-line-soft">
              <td className="py-1.5">
                {ln.kind === "credit_note" ? "Gutschrift " : ""}
                {ln.supplier_number ?? ln.number}
              </td>
              <td className="py-1.5 text-right tabular-nums">{formatMoney(ln.open_amount)}</td>
              <td className="py-1.5 pl-3">
                {ln.skonto_possible ? (
                  <Checkbox
                    label={`${formatMoney(ln.skonto_possible)} bis ${formatDate(ln.skonto_until)}`}
                    checked={input.items.find((i) => i.invoice_id === ln.invoice_id)?.skonto ?? true}
                    onChange={(e) => onSkonto(ln.invoice_id, e.target.checked)}
                  />
                ) : (
                  <span className="text-faint">{ln.skonto_until ? `abgelaufen (${formatDate(ln.skonto_until)})` : "–"}</span>
                )}
              </td>
              <td className="py-1.5 text-right tabular-nums">{formatMoney(ln.amount)}</td>
            </tr>
          ))}
          <tr className="border-t border-line font-semibold">
            <td className="py-1.5" colSpan={3}>
              Überweisen
            </td>
            <td className="py-1.5 text-right tabular-nums">{formatMoney(p.amount)}</td>
          </tr>
        </tbody>
      </table>
      {p.accounts.length > 1 && (
        <Field label="Bankverbindung des Lieferanten" className="max-w-[420px]">
          {(fid) => (
            <Select id={fid} value={p.bank_account_id ?? ""} onChange={(e) => onAccount(e.target.value)}>
              {p.accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {formatIban(a.iban)}
                  {a.holder ? ` · ${a.holder}` : ""}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}
      <dl className="m-0 grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-1">
        <Row label="Empfänger" value={p.recipient || "–"} />
        <Row label="IBAN" value={p.iban ? `${formatIban(p.iban)}${p.iban_source === "invoice" ? " (laut Beleg)" : ""}` : "–"} />
        <Row label="Verwendungszweck" value={p.reference} />
      </dl>
      <SupplierBankHint preview={p} />
      {p.warnings.length > 0 && (
        <ul role="status" className="m-0 list-none border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          {p.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <ErrorBox message={p.errors[0] ?? message} />
      {canPay && (
        <div>
          <Button variant="primary" onClick={() => void submit()} disabled={p.errors.length > 0 || create.isPending || preview.isFetching}>
            <QrCode size={15} aria-hidden="true" /> Überweisung vorbereiten
          </Button>
          <p className="mt-1 mb-0 text-[12.5px] text-muted">
            Erzeugt den GiroCode und vermerkt die Überweisung als vorbereitet; mit eingerichtetem FinTS lässt sie sich danach direkt
            senden. Bezahlt ist der Beleg erst mit dem Kontoauszug (Bank) oder einer erfassten
            Zahlung.
          </p>
        </div>
      )}
    </div>
  );
}

/**
 * Bankverbindung des Lieferanten (seit 0.58): IBAN vom Beleg in den Stamm übernehmen oder zum
 * Eintragen in die Kundenakte springen.
 */
function SupplierBankHint({ preview }: { preview: TransferPreview }) {
  const canParties = useCan("parties.write");
  const save = useEiMutation((invoiceId: string) => http.post<Invoice>(`${BASE}/invoices/${invoiceId}/iban-to-supplier`, {}));
  if (!preview.party_id) return null;
  const edit = `/kunden/${preview.party_id}/bearbeiten`;
  if (preview.iban_source === "invoice" && preview.iban_invoice_id && canParties)
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => void save.mutateAsync(preview.iban_invoice_id ?? "")} disabled={save.isPending}>
          <Landmark size={15} aria-hidden="true" /> IBAN beim Lieferanten speichern
        </Button>
        <span className="text-[12.5px] text-muted">Vorher prüfen, ob sie stimmt; danach gilt sie für alle Rechnungen dieses Lieferanten.</span>
        <ErrorBox message={save.error?.message} />
      </div>
    );
  if (!preview.iban || preview.warnings.some((w) => w.includes("weicht von der Bankverbindung")))
    return (
      <p className="m-0 text-[12.5px]">
        <Link to={edit}>Bankverbindungen des Lieferanten {preview.iban ? "ansehen" : "eintragen"}</Link>
      </p>
    );
  return null;
}

/** IBAN laut Beleg mit Abgleich gegen den Lieferantenstamm (Angaben eines gebuchten Belegs). */
export function IbanCheck({ invoice }: { invoice: Invoice }) {
  const canParties = useCan("parties.write");
  const save = useEiMutation(() => http.post<Invoice>(`${BASE}/invoices/${invoice.id}/iban-to-supplier`, {}));
  if (!invoice.iban) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span className="font-mono">{formatIban(invoice.iban)}</span>
      {invoice.iban_check === "match" && <Badge tone="good">wie im Lieferantenstamm</Badge>}
      {invoice.iban_check === "differs" && (
        <Badge tone="warn" title="Vor dem Überweisen beim Lieferanten nachfragen (gefälschte Rechnungen)">
          weicht vom Lieferantenstamm ab
        </Badge>
      )}
      {invoice.iban_check === "missing" && <Badge>nicht im Lieferantenstamm</Badge>}
      {invoice.iban_check !== "match" && invoice.iban_check !== null && canParties && (
        <Button variant="ghost" onClick={() => void save.mutateAsync(undefined)} disabled={save.isPending}>
          Beim Lieferanten speichern
        </Button>
      )}
      {invoice.party_id && invoice.iban_check === "differs" && (
        <Link to={`/kunden/${invoice.party_id}/bearbeiten`} className="text-[12.5px]">
          Bankverbindungen ansehen
        </Link>
      )}
      <ErrorBox message={save.error?.message} />
    </span>
  );
}

/** Vermerke „vorbereitet“ mit „QR anzeigen“ und „Vermerk entfernen“. */
export function TransferNotes({ notes }: { notes: TransferNote[] }) {
  const canPay = useCan("eingangsrechnungen.pay");
  const dialog = useDialog();
  const [shown, setShown] = useState<string | null>(null);
  const transfer = useTransfer(shown);
  const remove = useEiMutation((id: string) => http.del<void>(`${BASE}/transfers/${id}`));
  if (notes.length === 0) return null;

  async function del(id: string) {
    const ok = await dialog.confirm({
      title: "Vermerk entfernen?",
      message: "Nur wenn die Überweisung nicht ausgeführt wurde. Bei einer Sammelüberweisung gilt das für alle Belege darin.",
      confirmLabel: "Entfernen",
      danger: true,
    });
    if (!ok) return;
    if (shown === id) setShown(null);
    await remove.mutateAsync(id);
  }

  return (
    <div className="flex flex-col gap-2">
      <ul className="m-0 flex list-none flex-col p-0">
        {notes.map((n) => (
          <li key={n.transfer_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
            <span>Vorbereitet am {formatDate(n.created_at)}</span>
            {n.created_by && <span className="text-muted">von {n.created_by}</span>}
            <OrderBadge state={n.order_state} />
            <span className="ml-auto tabular-nums">{formatMoney(n.amount)}</span>
            <IconButton label="Überweisung anzeigen" onClick={() => setShown(shown === n.transfer_id ? null : n.transfer_id)}>
              <QrCode size={15} aria-hidden="true" />
            </IconButton>
            {canPay && !n.order_state && (
              <IconButton label="Vermerk entfernen" onClick={() => void del(n.transfer_id)}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            )}
          </li>
        ))}
      </ul>
      {shown && transfer.data && <TransferQr transfer={transfer.data} onClose={() => setShown(null)} />}
    </div>
  );
}

/** Karte an einer offenen Eingangsrechnung (Tab „Zahlungen“). */
export function TransferCard({ invoice, open, onOpen }: { invoice: Invoice; open: boolean; onOpen: (open: boolean) => void }) {
  const canPay = useCan("eingangsrechnungen.pay");
  const setOpen = onOpen;
  const [skonto, setSkonto] = useState(true);
  const [account, setAccount] = useState<string | null>(null);
  const payable = invoice.kind === "invoice" && (invoice.status === "open" || invoice.status === "partial");
  if (!payable && invoice.transfers.length === 0) return null;

  return (
    <Card>
      <CardTitle
        title="Überweisung"
        sub={invoice.transfers.length ? "schon vorbereitet, Zahlung kommt mit dem Kontoauszug" : "GiroCode für die Banking-App"}
      />
      <div className="mt-3 flex flex-col gap-3">
        <TransferNotes notes={invoice.transfers} />
        {payable && canPay && !open && (
          <div>
            <Button onClick={() => setOpen(true)}>
              <QrCode size={15} aria-hidden="true" /> Überweisung vorbereiten …
            </Button>
          </div>
        )}
        {payable && open && (
          <TransferPanel
            input={{ items: [{ invoice_id: invoice.id, skonto }], bank_account_id: account }}
            onSkonto={(_, value) => setSkonto(value)}
            onAccount={setAccount}
            onClose={() => setOpen(false)}
          />
        )}
      </div>
    </Card>
  );
}
