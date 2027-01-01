// Sammelauftrag über FinTS senden (seit 0.95): mehrere Überweisungen, eine Freigabe.
import { useState } from "react";

import {
  Badge,
  Button,
  ErrorBox,
  formatDate,
  formatMoney,
  http,
  useDialog,
  useMutation,
  useQuery,
  useQueryClient,
} from "@auvo/core";

import type { BatchItem, BatchView, PayeeCheck, TransferOrder, TransferStep } from "./api";
import { formatIban, PayeeLine, Running, StartForm } from "./TransferSend";

const BASE = "/api/bank/transfer-batches";
const isOpen = (i: BatchItem) => !i.order || i.order.status === "check" || i.order.status === "rejected";
const sum = (items: BatchItem[]) => items.reduce((cents, i) => cents + Math.round(Number(i.amount) * 100), 0) / 100;

export function BatchSend({ id }: { id: string }) {
  const client = useQueryClient();
  const key = ["bank", "transfer-batch", id];
  const view = useQuery({ queryKey: key, queryFn: () => http.get<BatchView>(`${BASE}/${id}`) });
  const [step, setStep] = useState<TransferStep | null>(null);
  // Überweisungen, die der Benutzer weglässt; ein falscher Name ist von selbst abgewählt
  const [skipped, setSkipped] = useState<Record<string, boolean>>({});
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["bank"] });
    void client.invalidateQueries({ queryKey: ["eingangsrechnungen"] });
  };
  if (view.error) return <ErrorBox message={view.error.message} />;
  const v = view.data;
  if (!v) return <p className="m-0 text-muted">Lädt …</p>;

  const open = v.items.filter(isOpen);
  const wrongName = (i: BatchItem) => i.order?.status === "rejected" && i.order.payee?.result === "none";
  const chosen = open.filter((i) => !i.problem && !(skipped[i.id] ?? wrongName(i)));
  const total = sum(chosen);
  const tooMuch = total > Number(v.limit);
  const unclear = v.items.filter((i) => i.order?.status === "unclear");
  const rejected = open.find((i) => i.order?.status === "rejected" && i.order.message)?.order;
  const onStep = (next: TransferStep) => {
    setStep(next.ask ? next : null);
    setSkipped({});
    refresh();
  };

  if (step) {
    const running = step.orders.map((o) => ({ order: o, item: v.items.find((i) => i.id === o.transfer_id) }));
    const amount = sum(running.flatMap((r) => (r.item ? [r.item] : [])));
    return (
      <section aria-label="Über FinTS senden" className="flex flex-col gap-3 border border-line-soft bg-head p-3">
        <Running
          step={step}
          what="den Sammelauftrag"
          confirm="Ich habe alle Empfänger und IBANs geprüft und will trotzdem überweisen"
          onStep={onStep}
        >
          <p className="m-0 font-semibold">
            {step.orders.length} Überweisungen, zusammen {formatMoney(amount)}
          </p>
          <ul className="m-0 flex list-none flex-col p-0">
            {running.map(({ order, item }) => (
              <li key={order.id} className="border-t border-line-soft py-2">
                <div className="flex flex-wrap justify-between gap-x-3">
                  <span>{order.recipient}</span>
                  <span className="tabular-nums">{formatMoney(order.amount)}</span>
                </div>
                {item && <div className="text-[12.5px] text-muted">{formatIban(item.iban)}</div>}
                {order.payee && <PayeeLine payee={order.payee} />}
              </li>
            ))}
          </ul>
        </Running>
      </section>
    );
  }

  return (
    <section aria-label="Über FinTS senden" className="flex flex-col gap-3 border border-line-soft bg-head p-3">
      <ul className="m-0 flex list-none flex-col p-0">
        {v.items.map((i) => (
          <li key={i.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-t-0">
            {isOpen(i) && (
              <input
                type="checkbox"
                aria-label={`${i.recipient} mitsenden`}
                className="mt-0.5 size-4 accent-[var(--color-accent)]"
                checked={chosen.includes(i)}
                disabled={!!i.problem}
                onChange={(e) => setSkipped({ ...skipped, [i.id]: !e.target.checked })}
              />
            )}
            <div className="min-w-0 flex-1">
              <div>{i.recipient}</div>
              <div className="text-[12.5px] break-words text-muted">
                {formatIban(i.iban)} · {i.reference}
              </div>
              {i.problem && <div className="text-warn-text">{i.problem}</div>}
              {wrongName(i) && <PayeeLine payee={i.order?.payee as PayeeCheck} />}
            </div>
            <ItemState order={i.order} />
            <span className="tabular-nums">{formatMoney(i.amount)}</span>
          </li>
        ))}
      </ul>
      {unclear.length > 0 && <Unclear id={id} items={unclear} onDone={refresh} />}
      {rejected && (
        <div role="status">
          <p className="m-0 text-warn-text">Nicht überwiesen ({formatDate(rejected.created_at)}).</p>
          <p className="m-0 text-muted">{rejected.message}</p>
        </div>
      )}
      {open.length > 0 &&
        (v.accounts.length === 0 ? (
          <p className="m-0 text-muted">Kein Konto mit FinTS-Zugang (Bank → Konten). Bitte die SEPA-Datei nutzen.</p>
        ) : !v.ready ? (
          <p className="m-0 text-muted">Registrierungsnummer fehlt (System → Module → Bank)</p>
        ) : Number(v.limit) === 0 ? (
          <p className="m-0 text-muted">Sammelaufträge über FinTS sind abgeschaltet (System → Module → Bank)</p>
        ) : chosen.length < 2 ? (
          <p className="m-0 text-muted">
            Ein Sammelauftrag braucht mindestens zwei Überweisungen. Einzelne lassen sich unter „Zuletzt vorbereitet“ senden.
          </p>
        ) : (
          <>
            {tooMuch && (
              <p className="m-0 text-warn-text">
                Die Summe {formatMoney(total)} liegt über dem Höchstbetrag je Sammelauftrag von {formatMoney(v.limit)} (System →
                Module → Bank).
              </p>
            )}
            <StartForm
              accounts={v.accounts}
              label={`${chosen.length} Überweisungen senden, ${formatMoney(total)}`}
              hint="Die Bank prüft zuerst Name und IBAN jedes Empfängers. Danach gibst du einmal für alle frei: Anzahl und Summe in der Banking-App vergleichen."
              disabled={tooMuch}
              send={(body) => http.post<TransferStep>(`${BASE}/${id}/start`, { ...body, transfer_ids: chosen.map((i) => i.id) })}
              onStep={onStep}
            />
          </>
        ))}
      {v.items.some((i) => i.order?.status === "accepted") && (
        <p className="m-0 text-[12.5px] text-muted">
          Bezahlt sind die Belege mit dem nächsten Kontoauszug. Bucht die Bank den Auftrag als eine Summe, lässt sie sich dort auf
          die Rechnungen verteilen.
        </p>
      )}
    </section>
  );
}

function ItemState({ order }: { order: TransferOrder | null }) {
  if (order?.status === "accepted") return <Badge tone="good">von der Bank angenommen</Badge>;
  if (order?.status === "unclear") return <Badge tone="warn">unklar</Badge>;
  if (order?.status === "sending") return <Badge tone="warn">wartet auf Freigabe</Badge>;
  return null;
}

/** Nach einem Abbruch: alle zusammen oder einzeln klären, die Bank kann auch nur einen Teil ausgeführt haben. */
function Unclear({ id, items, onDone }: { id: string; items: BatchItem[]; onDone: () => void }) {
  const dialog = useDialog();
  const resolve = useMutation({
    mutationFn: ({ transfer, executed }: { transfer?: string; executed: boolean }) =>
      http.post(transfer ? `/api/bank/transfers/${transfer}/resolve` : `${BASE}/${id}/resolve`, { executed }),
    onSuccess: onDone,
  });

  async function settle(executed: boolean, item?: BatchItem) {
    const who = item ? `Überweisung an ${item.recipient}` : `Alle ${items.length} Überweisungen`;
    const ok = await dialog.confirm({
      title: `${who}: ${executed ? "im Konto zu sehen?" : "nicht im Konto zu sehen?"}`,
      message: executed
        ? "Das gilt dann als angenommen."
        : "Auch vorgemerkte Umsätze und offene Aufträge prüfen. Danach lässt sich noch einmal senden, sonst wird doppelt überwiesen.",
      confirmLabel: executed ? "Ist ausgeführt" : "Nicht ausgeführt",
      danger: !executed,
    });
    if (ok) await resolve.mutateAsync({ transfer: item?.id, executed }).catch(() => undefined);
  }

  const buttons = (item?: BatchItem) => (
    <span className="flex flex-wrap gap-2">
      <Button onClick={() => void settle(true, item)} disabled={resolve.isPending} aria-label={item && `${item.recipient}: wurde ausgeführt`}>
        {item ? "Ausgeführt" : "Alle ausgeführt"}
      </Button>
      <Button
        onClick={() => void settle(false, item)}
        disabled={resolve.isPending}
        aria-label={item && `${item.recipient}: wurde nicht ausgeführt`}
      >
        {item ? "Nicht ausgeführt" : "Keine ausgeführt"}
      </Button>
    </span>
  );
  return (
    <div role="alert" className="flex flex-col gap-2 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
      <strong>Unklar, ob überwiesen wurde</strong>
      {items[0]?.order?.message && <span>{items[0].order.message}</span>}
      <span>Bitte im Online-Banking nachsehen und hier eintragen. Bis dahin sind diese Überweisungen gesperrt.</span>
      {buttons()}
      {items.length > 1 && (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {items.map((i) => (
            <li key={i.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-2">
              <span>
                {i.recipient}, {formatMoney(i.amount)}
              </span>
              {buttons(i)}
            </li>
          ))}
        </ul>
      )}
      <ErrorBox message={resolve.error?.message} />
    </div>
  );
}
