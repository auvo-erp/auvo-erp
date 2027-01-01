import { FileDown, FilePlus2 } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, formatNumber, fromInput, http, Input, saveBlob, toInput, UNITS } from "@auvo/core";

import { openQuantity, type Order, type OrderLine, type Rest, todayIso, useAuftraegeMutation } from "./api";

const unitOf = (line: OrderLine) => UNITS[line.unit ?? ""] ?? "";

/** Karte „Lieferung“: je Position bestellt, geliefert, offen; daraus der nächste Lieferschein. */
export function DeliveryCard({ order, canCreate, unsaved }: { order: Order; canCreate: boolean; unsaved: boolean }) {
  const lines = order.lines.filter((l) => (l.kind === "item" || l.kind === "free") && Number(l.quantity) !== 0);
  const open = lines.filter((l) => openQuantity(l) !== 0);
  const [amounts, setAmounts] = useState<Record<string, string>>(() =>
    Object.fromEntries(open.map((l) => [l.id, toInput(String(openQuantity(l)))])),
  );
  const [day, setDay] = useState(todayIso);
  const [message, setMessage] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const base = `/api/auftraege/orders/${order.id}`;
  const create = useAuftraegeMutation((body: unknown) => http.post<Order>(`${base}/documents`, body));
  const editing = canCreate && open.length > 0;
  const billed = lines.some((l) => Number(l.invoiced ?? 0) !== 0);

  const body = () => ({
    kind: "delivery_note",
    delivery_date: day || null,
    lines: open.map((l) => ({ line_id: l.id, quantity: fromInput(amounts[l.id] ?? "") ?? "0" })),
  });

  async function run(fn: () => Promise<unknown>) {
    setMessage(null);
    setErrors({});
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Lieferung"
        sub={
          editing
            ? "Mengen anpassen, wenn nur ein Teil geliefert wird. Der Rest bleibt offen."
            : open.length === 0
              ? "Alles geliefert."
              : undefined
        }
      />
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Position</th>
              <th className="pb-1 pl-3 text-right font-medium">Bestellt</th>
              <th className="pb-1 pl-3 text-right font-medium">Geliefert</th>
              {billed && <th className="hidden sm:table-cell pb-1 pl-3 text-right font-medium">Berechnet</th>}
              <th className="pb-1 pl-3 text-right font-medium">{editing ? "Jetzt liefern" : "Offen"}</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const rest = openQuantity(l);
              const index = open.indexOf(l);
              const error = errors[`lines.${index}.quantity`];
              return (
                <tr key={l.id} className="border-t border-line-soft">
                  <td className="py-1.5 break-words">
                    {l.name} <span className="text-[12px] whitespace-nowrap text-muted">{unitOf(l)}</span>
                    {Number(l.invoiced) ? <span className="block text-[12px] text-muted sm:hidden">{formatNumber(l.invoiced ?? "0")} berechnet</span> : null}
                  </td>
                  <td className="py-1.5 pl-3 text-right tabular-nums">{formatNumber(l.quantity)}</td>
                  <td className="py-1.5 pl-3 text-right tabular-nums">{Number(l.delivered) ? formatNumber(l.delivered) : "–"}</td>
                  {billed && (
                    <td className="hidden py-1.5 pl-3 text-right tabular-nums sm:table-cell">{Number(l.invoiced) ? formatNumber(l.invoiced ?? "0") : "–"}</td>
                  )}
                  <td className="py-1.5 pl-3 text-right tabular-nums">
                    {editing && rest !== 0 ? (
                      <>
                        <Input
                          aria-label={`Jetzt liefern: ${l.name}`}
                          aria-invalid={error ? true : undefined}
                          inputMode="decimal"
                          className="ml-auto w-20! text-right"
                          value={amounts[l.id] ?? ""}
                          onChange={(e) => setAmounts((a) => ({ ...a, [l.id]: e.target.value }))}
                        />
                        {error && <span className="block text-[12px] text-warn-text">{error}</span>}
                      </>
                    ) : rest === 0 ? (
                      "–"
                    ) : (
                      formatNumber(String(rest))
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {editing && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Lieferdatum">{(id) => <Input id={id} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Button
            variant="ghost"
            disabled={unsaved}
            onClick={() => run(async () => saveBlob(await http.blob(`${base}/delivery-preview`, "POST", body()), "Lieferschein_Vorschau.pdf"))}
          >
            <FileDown size={15} aria-hidden="true" /> Vorschau
          </Button>
          <Button disabled={unsaved || create.isPending} onClick={() => run(() => create.mutateAsync(body()))}>
            <FilePlus2 size={15} aria-hidden="true" /> Lieferschein erstellen
          </Button>
          {unsaved && <span className="py-2 text-[12.5px] text-muted">Erst die Änderungen am Auftrag speichern.</span>}
        </div>
      )}
      <ErrorBox message={message} />
    </Card>
  );
}

/** Rückfrage bei „Erledigt“ nach einer Teillieferung. */
export function RestQuestion({
  order,
  busy,
  onChoose,
  onClose,
}: {
  order: Order;
  busy: boolean;
  onChoose: (rest: Rest) => void;
  onClose: () => void;
}) {
  const open = order.lines.filter((l) => openQuantity(l) !== 0);
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Was ist mit dem offenen Rest?" sub="Von diesem Auftrag ist noch nicht alles geliefert:" />
      <ul className="m-0 pl-5">
        {open.map((l) => (
          <li key={l.id}>
            {formatNumber(String(openQuantity(l)))} {unitOf(l)} {l.name}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => onChoose("delivered")}>
          Ist auch geliefert
        </Button>
        <Button disabled={busy} onClick={() => onChoose("dropped")}>
          Entfällt
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
      <p className="m-0 text-[12.5px] text-muted">
        „Ist auch geliefert“ bucht den Rest vom Lager ab. „Entfällt“ gibt ihn frei
        {order.partly_invoiced ? "; berechnet wird dann nur noch, was geliefert ist." : "; vor der Rechnung dann die Mengen im Auftrag kürzen."}
      </p>
    </Card>
  );
}
