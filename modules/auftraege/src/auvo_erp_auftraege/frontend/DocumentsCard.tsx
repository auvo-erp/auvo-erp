import { Ban, FileDown, FilePlus2 } from "lucide-react";
import { useState } from "react";

import { ApiError, Badge, Button, Card, CardTitle, ErrorBox, formatDate, formatNumber, http, saveBlob, UNITS, useDialog } from "@auvo/core";

import { DOCUMENT_LABEL, type DocumentKind, documentFilename, type Order, useAuftraegeMutation } from "./api";

type Props = { order: Order; canWrite: boolean; editable: boolean; beforeStore: () => Promise<boolean> };

/** Aufbewahrte Belege (Auftragsbestätigungen in Fassungen, Lieferscheine) und Vorschau. */
export function DocumentsCard({ order, canWrite, editable, beforeStore }: Props) {
  const [message, setMessage] = useState<string | null>(null);
  const base = `/api/auftraege/orders/${order.id}`;
  const dialog = useDialog();
  const cancel = useAuftraegeMutation((id: string) => http.post<Order>(`${base}/documents/${id}/cancel`));
  const store = useAuftraegeMutation((kind: DocumentKind) => http.post<Order>(`${base}/documents`, { kind }));

  async function run(fn: () => Promise<void>) {
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  const preview = (kind: DocumentKind) =>
    run(async () => {
      if (!(await beforeStore())) return;
      saveBlob(await http.blob(`${base}/preview?kind=${kind}`), `${DOCUMENT_LABEL[kind]}_Vorschau.pdf`);
    });
  const create = (kind: DocumentKind) =>
    run(async () => {
      if (!(await beforeStore())) return;
      await store.mutateAsync(kind);
    });
  const download = (id: string, filename: string) =>
    run(async () => saveBlob(await http.blob(`${base}/documents/${id}/pdf`), filename));

  const cancelNote = (id: string, number: string) =>
    run(async () => {
      const ok = await dialog.confirm({
        title: `Lieferschein ${number} stornieren?`,
        message: "Seine Mengen gelten wieder als nicht geliefert, das Lager bucht sie zurück. Nummer und PDF bleiben.",
        confirmLabel: "Stornieren",
        danger: true,
      });
      if (ok) await cancel.mutateAsync(id);
    });

  const confirmed = order.status !== "draft";
  // Lieferscheine mit Mengen entstehen in der Karte „Lieferung“
  const legacy = order.delivery_state === "legacy";
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Belege"
        sub={
          confirmed
            ? "Jeder Beleg bleibt unverändert gespeichert."
            : "Mit der Bestätigung wird die Auftragsbestätigung erzeugt und aufbewahrt."
        }
      />
      {order.changed_since_confirmation && (
        <p role="status" className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          Der Auftrag wurde seit der letzten Auftragsbestätigung geändert.
        </p>
      )}
      <ErrorBox message={message} />
      {order.documents.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
          {order.documents.map((d) => {
            const filename = documentFilename(d, order.number);
            return (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-1.5">
                <span>
                  <span className="font-semibold">{DOCUMENT_LABEL[d.kind]}</span>
                  {d.number && <span className="font-mono text-[12.5px]"> {d.number}</span>}
                  {!d.number && d.revision > 1 && <span className="text-muted"> · Fassung {d.revision}</span>}
                  <span className="text-[12.5px] text-muted">
                    {" "}
                    · {formatDate(d.delivery_date ?? d.created_at)}
                    {d.sent_at && ` · versendet am ${formatDate(d.sent_at)}`}
                  </span>
                  {d.cancelled_at && (
                    <span className="ml-2">
                      <Badge tone="cancelled">Storniert</Badge>
                    </span>
                  )}
                  {d.lines.length > 0 && (
                    <span className="block text-[12.5px] text-muted">
                      {d.lines.map((x) => `${formatNumber(x.quantity)} ${UNITS[x.unit ?? ""] ?? ""} ${x.name ?? ""}`).join(", ")}
                    </span>
                  )}
                </span>
                <span className="flex gap-1.5">
                  {canWrite && d.number && !d.cancelled_at && (order.status === "confirmed" || order.status === "in_progress") && (
                    <Button
                      variant="ghost"
                      aria-label={`Lieferschein ${d.number} stornieren`}
                      disabled={cancel.isPending}
                      onClick={() => cancelNote(d.id, d.number ?? "")}
                    >
                      <Ban size={15} aria-hidden="true" /> Stornieren
                    </Button>
                  )}
                  <Button variant="ghost" onClick={() => download(d.id, filename)} aria-label={`${filename} herunterladen`}>
                    <FileDown size={15} aria-hidden="true" /> PDF
                  </Button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" onClick={() => preview("confirmation")}>
          <FileDown size={15} aria-hidden="true" /> Vorschau Auftragsbestätigung
        </Button>
        {(!confirmed || legacy) && (
          <Button variant="ghost" onClick={() => preview("delivery_note")}>
            <FileDown size={15} aria-hidden="true" /> Vorschau Lieferschein
          </Button>
        )}
        {canWrite && confirmed && editable && (
          <>
            {order.changed_since_confirmation && (
              <Button onClick={() => create("confirmation")} disabled={store.isPending}>
                <FilePlus2 size={15} aria-hidden="true" /> Geänderte Bestätigung aufbewahren
              </Button>
            )}
            {legacy && (
              <Button onClick={() => create("delivery_note")} disabled={store.isPending}>
                <FilePlus2 size={15} aria-hidden="true" /> Lieferschein erstellen
              </Button>
            )}
          </>
        )}
      </div>
    </Card>
  );
}
