// Finanzen → Überweisungen (seit 0.56): offene Eingangsrechnungen je Lieferant, Auswahl für eine
// (Sammel-)Überweisung mit GiroCode, mehrere Lieferanten als SEPA-Datei (seit 0.57) oder als
// Sammelauftrag über FinTS (seit 0.95), zuletzt vorbereitete Überweisungen.
import { Download, FileDown, Layers, QrCode, Send, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  FieldAction,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Input,
  Link,
  ModuleSlot,
  saveBlob,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  BASE,
  type OpenTransferGroup,
  type TransferBatch,
  type TransferItemInput,
  today,
  useEiMutation,
  useOpenTransfers,
  useTransfer,
  useTransferBatch,
  useTransfers,
} from "./api";
import { OrderBadge, TransferPanel, TransferQr } from "./Transfer";

function groupKey(g: OpenTransferGroup): string {
  return g.party_id ?? g.invoices[0]?.id ?? "";
}

type Selection = { items: TransferItemInput[]; account: string | null };

export function TransfersPage() {
  const open = useOpenTransfers();
  // Auswahl je Lieferant (Gruppe); mehrere Gruppen ergeben eine SEPA-Datei
  const [sel, setSel] = useState<Record<string, Selection>>({});
  // geöffneter Sammelauftrag, nach dem Anlegen mit den Hinweisen aus der Vorschau
  const [batch, setBatch] = useState<{ id: string; warnings: string[] } | null>(null);

  function showBatch(value: { id: string; warnings: string[] } | null) {
    setBatch(value);
    if (value) window.scrollTo?.({ top: 0 });
  }

  function put(key: string, value: Selection | null) {
    setSel((old) => {
      const next = { ...old };
      if (value && value.items.length) next[key] = value;
      else delete next[key];
      return next;
    });
  }

  function toggle(g: OpenTransferGroup, invoiceId: string, checked: boolean) {
    const key = groupKey(g);
    const current = sel[key] ?? { items: [], account: null };
    const items = checked
      ? [...current.items, { invoice_id: invoiceId, skonto: true }]
      : current.items.filter((i) => i.invoice_id !== invoiceId);
    put(key, { ...current, items });
  }

  function selectAll(g: OpenTransferGroup) {
    put(groupKey(g), {
      items: g.invoices.filter((i) => i.prepared.length === 0).map((i) => ({ invoice_id: i.id, skonto: true })),
      account: sel[groupKey(g)]?.account ?? null,
    });
  }

  const groups = open.data ?? [];
  const selected = Object.values(sel);
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Überweisungen</h1>
        <p className="mt-1 mb-0 text-muted">
          Offene Eingangsrechnungen je Lieferant. Belege anhaken und vorbereiten, dann den GiroCode in der Banking-App scannen oder direkt über FinTS senden; mehrere Belege
          eines Lieferanten werden zu einer Überweisung, mehrere Lieferanten gehen als Sammelauftrag über FinTS oder als SEPA-Datei.
        </p>
      </div>
      {batch && <BatchCard key={batch.id} id={batch.id} warnings={batch.warnings} onClose={() => showBatch(null)} />}
      {selected.length > 0 && (
        <SelectionBar
          selected={selected}
          onDone={() => setSel({})}
          onBatch={(b) => {
            setSel({});
            showBatch({ id: b.id, warnings: b.transfers.flatMap((t) => t.warnings.map((w) => `${t.recipient}: ${w}`)) });
          }}
        />
      )}
      {open.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {open.data && groups.length === 0 && (
        <Card>
          <p className="m-0 text-muted">Keine offenen Eingangsrechnungen.</p>
        </Card>
      )}
      {groups.map((g) => {
        const key = groupKey(g);
        const active = sel[key] ?? null;
        const chosen = new Set(active?.items.map((i) => i.invoice_id));
        return (
          <Card key={key}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <CardTitle
                title={g.supplier || "Ohne Lieferant"}
                sub={`zu zahlen ${formatMoney(g.total)}${g.has_account ? "" : g.party_id ? " · keine Bankverbindung im Lieferantenstamm" : " · nicht im Lieferantenstamm"}`}
              />
              <div className="flex gap-2">
                {g.party_id && (
                  <Link to={`/kunden/${g.party_id}`} className="text-[12.5px]">
                    Lieferant öffnen
                  </Link>
                )}
                {g.invoices.length > 1 && g.party_id && (
                  <Button variant="ghost" onClick={() => selectAll(g)}>
                    Alle auswählen
                  </Button>
                )}
              </div>
            </div>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[540px] border-collapse text-[13px]">
                <thead>
                  <tr className="text-left text-muted">
                    <th className="w-8 py-1 font-medium">
                      <span className="sr-only">Auswahl</span>
                    </th>
                    <th className="py-1 font-medium">Beleg</th>
                    <th className="py-1 font-medium">Datum</th>
                    <th className="py-1 font-medium">Fällig</th>
                    <th className="py-1 font-medium">Skonto bis</th>
                    <th className="py-1 text-right font-medium">offen</th>
                  </tr>
                </thead>
                <tbody>
                  {g.invoices.map((i) => {
                    const label = `${i.kind === "credit_note" ? "Gutschrift " : ""}${i.supplier_number ?? i.number ?? ""}`;
                    // ohne Lieferant im Stamm nur einzeln
                    const disabled = !g.party_id && !!active && !chosen.has(i.id);
                    return (
                      <tr key={i.id} className="border-t border-line-soft">
                        <td className="py-1.5">
                          <input
                            type="checkbox"
                            aria-label={`${label} auswählen`}
                            className="size-4 accent-[var(--color-accent)]"
                            checked={chosen.has(i.id)}
                            disabled={disabled}
                            onChange={(e) => toggle(g, i.id, e.target.checked)}
                          />
                        </td>
                        <td className="py-1.5">
                          <Link to={`/eingangsrechnungen/${i.id}`}>{label}</Link>
                          {i.prepared.length > 0 && (
                            <>
                              {" "}
                              {i.prepared.some((n) => n.order_state) ? (
                                <OrderBadge state={i.prepared.find((n) => n.order_state)?.order_state} />
                              ) : (
                                <Badge tone="info" title={`von ${i.prepared[0].created_by ?? "unbekannt"}`}>
                                  vorbereitet {formatDate(i.prepared[0].created_at)}
                                </Badge>
                              )}
                            </>
                          )}
                        </td>
                        <td className="py-1.5">{formatDate(i.invoice_date)}</td>
                        <td className="py-1.5">
                          {i.kind === "invoice" ? formatDate(i.due_date) : "–"}
                          {i.overdue && (
                            <>
                              {" "}
                              <Badge tone="warn">überfällig</Badge>
                            </>
                          )}
                        </td>
                        <td className="py-1.5">
                          {i.skonto_possible ? (
                            <span className="text-good-text">
                              {formatDate(i.skonto_until)} ({formatMoney(i.skonto_possible)})
                            </span>
                          ) : (
                            <span className="text-faint">{i.skonto_until && i.skonto_until < today() ? "abgelaufen" : "–"}</span>
                          )}
                        </td>
                        <td className="py-1.5 text-right tabular-nums">
                          {i.kind === "credit_note" ? "−" : ""}
                          {formatMoney(i.open_amount)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {active && (
              <div className="mt-4 border-t border-line pt-4">
                <TransferPanel
                  input={{ items: active.items, bank_account_id: active.account }}
                  onSkonto={(id, skonto) =>
                    put(key, { ...active, items: active.items.map((x) => (x.invoice_id === id ? { ...x, skonto } : x)) })
                  }
                  onAccount={(account) => put(key, { ...active, account })}
                  onClose={() => put(key, null)}
                />
              </div>
            )}
          </Card>
        );
      })}
      <RecentTransfers onBatch={(id) => showBatch({ id, warnings: [] })} />
    </div>
  );
}

/** Sammelauftrag: Vermerke entfernen, solange nichts gesendet ist; das Senden zeigt das Modul Bank. */
function BatchCard({ id, warnings, onClose }: { id: string; warnings: string[]; onClose: () => void }) {
  const canPay = useCan("eingangsrechnungen.pay");
  const dialog = useDialog();
  const batch = useTransferBatch(id);
  const remove = useEiMutation(() => http.del<void>(`${BASE}/transfers/batches/${id}`));
  if (batch.error) return <ErrorBox message={batch.error.message} />;
  if (!batch.data) return null;
  const { transfers, amount } = batch.data;

  async function discard() {
    const ok = await dialog.confirm({
      title: "Sammelauftrag verwerfen?",
      message: "Die Belege gelten danach wieder als nicht vorbereitet.",
      confirmLabel: "Verwerfen",
      danger: true,
    });
    if (!ok) return;
    try {
      await remove.mutateAsync(undefined);
      onClose();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
    }
  }

  return (
    <Card>
      <CardTitle title="Sammelauftrag über FinTS" sub={`${transfers.length} Überweisungen, zusammen ${formatMoney(amount)}`} />
      <div className="mt-3 flex flex-col gap-3">
        {warnings.length > 0 && (
          <ul role="status" className="m-0 list-none border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        <ModuleSlot slot="eingangsrechnungen.batch" id={id} fallback={null} />
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" onClick={onClose}>
            Schließen
          </Button>
          {canPay && transfers.every((t) => !t.order_state) && (
            <Button variant="ghost" onClick={() => void discard()} disabled={remove.isPending}>
              <Trash2 size={15} aria-hidden="true" /> Sammelauftrag verwerfen
            </Button>
          )}
        </div>
        <ErrorBox message={remove.error?.message} />
      </div>
    </Card>
  );
}

/** Ausgewählte Lieferanten: Sammelauftrag über FinTS (ab zwei) oder SEPA-Datei (pain.001) fürs Onlinebanking. */
function SelectionBar({
  selected,
  onDone,
  onBatch,
}: {
  selected: Selection[];
  onDone: () => void;
  onBatch: (batch: TransferBatch) => void;
}) {
  const canPay = useCan("eingangsrechnungen.pay");
  const canSend = useCan("bank.pay");
  const [day, setDay] = useState(today);
  const [message, setMessage] = useState<string | null>(null);
  const create = useEiMutation((body: unknown) => http.blob(`${BASE}/transfers/sepa`, "POST", body));
  const collect = useEiMutation((body: unknown) => http.post<TransferBatch>(`${BASE}/transfers/batches`, body));
  if (!canPay) return null;

  const transfers = selected.map((s) => ({ items: s.items, bank_account_id: s.account }));

  async function prepare() {
    setMessage(null);
    try {
      onBatch(await collect.mutateAsync({ transfers }));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  async function submit() {
    setMessage(null);
    try {
      const blob = await create.mutateAsync({ transfers, execution_date: day });
      saveBlob(blob, `sepa-ueberweisungen-${day}.xml`);
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  const count = selected.length;
  return (
    <Card>
      <CardTitle
        title={`${count} ${count === 1 ? "Überweisung" : "Überweisungen"} ausgewählt`}
        sub={`${canSend && count > 1 ? "Mit einer Freigabe über FinTS senden oder als" : "Als"} SEPA-Datei im Onlinebanking hochladen (z. B. „SEPA-Datei“ oder „Sammelauftrag“); freigegeben wird dort mit TAN. Je Lieferant eine Buchung.`}
      />
      {canSend && count > 1 && (
        <div className="mt-3">
          <Button variant="primary" onClick={() => void prepare()} disabled={collect.isPending || create.isPending}>
            <Send size={15} aria-hidden="true" /> Über FinTS senden …
          </Button>
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-start gap-2">
        <Field label="Ausführen am" className="w-[170px]">
          {(fid) => <Input id={fid} type="date" min={today()} value={day} onChange={(e) => setDay(e.target.value)} />}
        </Field>
        <FieldAction>
          <Button
            variant={canSend && count > 1 ? undefined : "primary"}
            onClick={() => void submit()}
            disabled={create.isPending || collect.isPending}
          >
            <FileDown size={15} aria-hidden="true" /> SEPA-Datei erstellen
          </Button>
        </FieldAction>
      </div>
      <ErrorBox message={message} />
    </Card>
  );
}

function RecentTransfers({ onBatch }: { onBatch: (id: string) => void }) {
  const canPay = useCan("eingangsrechnungen.pay");
  const dialog = useDialog();
  const list = useTransfers();
  const [shown, setShown] = useState<string | null>(null);
  const transfer = useTransfer(shown);
  const remove = useEiMutation((id: string) => http.del<void>(`${BASE}/transfers/${id}`));
  if (!list.data?.length) return null;

  async function download(msgId: string) {
    const ok = await dialog.confirm({
      title: "SEPA-Datei erneut herunterladen?",
      message: "Nur hochladen, wenn die erste Datei nicht bei der Bank angekommen ist; sonst wird doppelt überwiesen.",
      confirmLabel: "Herunterladen",
    });
    if (!ok) return;
    saveBlob(await http.blob(`${BASE}/transfers/sepa/${encodeURIComponent(msgId)}`), `${msgId}.xml`);
  }

  async function del(id: string) {
    const ok = await dialog.confirm({
      title: "Vermerk entfernen?",
      message: "Nur wenn die Überweisung nicht ausgeführt wurde. Die Belege gelten danach wieder als nicht vorbereitet.",
      confirmLabel: "Entfernen",
      danger: true,
    });
    if (!ok) return;
    if (shown === id) setShown(null);
    await remove.mutateAsync(id);
  }

  return (
    <Card>
      <CardTitle title="Zuletzt vorbereitet" sub="Bezahlt sind die Belege erst mit dem Kontoauszug oder einer erfassten Zahlung." />
      <ul className="mt-3 mb-0 flex list-none flex-col p-0">
        {list.data.map((t) => (
          <li key={t.id} className="border-t border-line-soft py-2">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="min-w-[90px]">{formatDate(t.created_at)}</span>
              <span>{t.recipient}</span>
              <span className="text-muted">
                {t.invoices.join(", ")}
                {t.created_by ? ` · ${t.created_by}` : ""}
              </span>
              {t.sepa_msg_id && (
                <Badge tone="info" title={t.sepa_msg_id}>
                  SEPA-Datei{t.execution_date ? `, ausführen am ${formatDate(t.execution_date)}` : ""}
                </Badge>
              )}
              {t.batch_id && <Badge tone="info">Sammelauftrag</Badge>}
              <OrderBadge state={t.order_state} />
              <span className="ml-auto tabular-nums">{formatMoney(t.amount)}</span>
              {t.batch_id && (
                <IconButton label="Sammelauftrag anzeigen" onClick={() => onBatch(t.batch_id ?? "")}>
                  <Layers size={15} aria-hidden="true" />
                </IconButton>
              )}
              {t.sepa_msg_id ? (
                <IconButton label="SEPA-Datei erneut herunterladen" onClick={() => void download(t.sepa_msg_id ?? "")}>
                  <Download size={15} aria-hidden="true" />
                </IconButton>
              ) : (
                <IconButton label="Überweisung anzeigen" onClick={() => setShown(shown === t.id ? null : t.id)}>
                  <QrCode size={15} aria-hidden="true" />
                </IconButton>
              )}
              {canPay && !t.order_state && (
                <IconButton label="Vermerk entfernen" onClick={() => void del(t.id)}>
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              )}
            </div>
            {shown === t.id && transfer.data && (
              <div className="mt-3">
                <TransferQr transfer={transfer.data} onClose={() => setShown(null)} />
              </div>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
