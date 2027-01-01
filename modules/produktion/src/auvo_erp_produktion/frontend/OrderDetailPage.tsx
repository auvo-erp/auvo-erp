import { useEffect, useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  ErrorBox,
  Field,
  formatDate,
  Input,
  Textarea,
  useCan,
  useDialog,
  useParams,
} from "@auvo/core";

import {
  useCancelCompletion,
  useCancelOrder,
  useCompleteOrder,
  useOrder,
} from "./api";
import { STATUS_LABEL } from "./OrdersPage";

const money = (v: string | null | undefined) =>
  v === null || v === undefined ? "–" : `${Number(v).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;

/** Produktionsauftrag im Detail: Prüfungen, Bedarf, Kalkulation, Fertigmeldung und Stornos. */
export function OrderDetailPage() {
  const { id } = useParams();
  const dialog = useDialog();
  const canWrite = useCan("produktion.write");
  const canComplete = useCan("produktion.complete");
  const { data, isLoading, error } = useOrder(id);
  const complete = useCompleteOrder();
  const cancelCompletion = useCancelCompletion();
  const cancelOrder = useCancelOrder();
  const [finishedQty, setFinishedQty] = useState("");
  const [completionDate, setCompletionDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [actuals, setActuals] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!data) return;
    const remaining = Number(data.quantity) - Number(data.completed_quantity);
    setFinishedQty(String(remaining));
    const share = Number(data.quantity) > 0 ? remaining / Number(data.quantity) : 0;
    const next: Record<string, string> = {};
    for (const line of data.lines) {
      next[line.id] = String(Math.round(Number(line.required_quantity) * share * 10000) / 10000);
    }
    setActuals(next);
  }, [data]);

  if (isLoading) return <p className="text-muted">Lädt …</p>;
  if (!data) return <p className="text-warn-text">{error?.message ?? "Auftrag nicht gefunden"}</p>;

  const open = data.status === "planned" || data.status === "running";
  const shortages = data.checks?.shortages ?? [];
  const warnings = data.checks?.warnings ?? [];

  const submitCompletion = async () => {
    try {
      await complete.mutateAsync({
        id: data.id,
        finished_quantity: finishedQty,
        completion_date: completionDate,
        notes: notes.trim() || null,
        actuals,
      });
      setNotes("");
    } catch {
      /* Fehler unten */
    }
  };

  const stornoCompletion = async (completionId: string) => {
    const reason = await dialog.prompt({ title: "Fertigmeldung stornieren", label: "Grund (Pflicht)", minLength: 1 });
    if (reason) {
      try {
        await cancelCompletion.mutateAsync({ id: completionId, reason });
      } catch {
        /* Fehler unten */
      }
    }
  };

  const stornoOrder = async () => {
    const reason = await dialog.prompt({ title: "Produktionsauftrag stornieren", label: "Grund", minLength: 1 });
    if (reason) {
      try {
        await cancelOrder.mutateAsync({ id: data.id, reason });
      } catch {
        /* Fehler unten */
      }
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/produktion", label: "Produktionsaufträge" }}
        number={data.number}
        title={data.product_name}
        badges={
          <>
            <Badge tone={data.status === "done" ? "good" : data.status === "cancelled" ? "cancelled" : data.status === "running" ? "accent" : "neutral"}>
              {STATUS_LABEL[data.status] ?? data.status}
            </Badge>
            {shortages.length > 0 && <Badge tone="warn">Material fehlt: {shortages.length}×</Badge>}
          </>
        }
        figures={[
          { label: "Menge", value: `${data.completed_quantity} / ${data.quantity} ${data.unit}` },
          { label: "Arbeitszeit", value: data.labor_hours ? `${Number(data.labor_hours).toLocaleString("de-DE")} h` : "–" },
          { label: "Selbstkosten/Stück", value: money(data.cost_per_unit) },
          ...(data.due_date ? [{ label: "Fertig bis", value: formatDate(data.due_date) }] : []),
        ]}
        actions={
          canWrite && open ? (
            <Button variant="danger" onClick={() => void stornoOrder()}>Auftrag stornieren</Button>
          ) : undefined
        }
      />

      {(warnings.length > 0 || shortages.length > 0) && (
        <Card>
          <CardTitle title="Prüfungen" />
          {warnings.map((w) => (
            <p key={w} className="mt-2 mb-0 text-warn-text">⚠ {w}</p>
          ))}
          {shortages.length > 0 && (
            <table className="mt-3 w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-line text-muted">
                  <th className="py-2 pr-3 font-medium">Rohmaterial</th>
                  <th className="py-2 pr-3 font-medium">Bedarf</th>
                  <th className="py-2 pr-3 font-medium">Verfügbar</th>
                  <th className="py-2 font-medium">Nachbestellen</th>
                </tr>
              </thead>
              <tbody>
                {shortages.map((s) => (
                  <tr key={s.item_id} className="border-b border-line last:border-0">
                    <td className="py-2 pr-3">{s.name} ({s.number})</td>
                    <td className="py-2 pr-3 tabular-nums">{s.required} {s.unit ?? ""}</td>
                    <td className="py-2 pr-3 tabular-nums">{s.available}</td>
                    <td className="py-2 font-semibold tabular-nums text-warn-text">{s.missing} {s.unit ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}

      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Card>
          <CardTitle title="Bedarf (Stückliste)" />
          <table className="mt-3 w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="py-2 pr-3 font-medium">Position</th>
                <th className="py-2 pr-3 font-medium">Je Stück</th>
                <th className="py-2 pr-3 font-medium">Verschnitt</th>
                <th className="py-2 pr-3 font-medium">Bedarf gesamt</th>
                <th className="py-2 font-medium">Preis</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((l) => (
                <tr key={l.id} className="border-b border-line last:border-0">
                  <td className="py-2 pr-3">
                    {l.kind === "labor" ? "Arbeitszeit" : `${l.item_name ?? ""} (${l.item_number ?? ""})`}
                  </td>
                  <td className="py-2 pr-3 tabular-nums">{l.quantity_per_unit} {l.unit ?? (l.kind === "labor" ? "h" : "")}</td>
                  <td className="py-2 pr-3 tabular-nums">{l.kind === "material" ? `${l.waste_percent} %` : "–"}</td>
                  <td className="py-2 pr-3 tabular-nums">{l.required_quantity} {l.unit ?? (l.kind === "labor" ? "h" : "")}</td>
                  <td className="py-2 tabular-nums">{money(l.unit_price_net)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card>
          <CardTitle title="Preiskalkulation" />
          <dl className="mt-3 mb-0 grid grid-cols-[1fr_auto] gap-y-2">
            <dt className="text-muted">Materialkosten</dt>
            <dd className="m-0 text-right tabular-nums">{money(data.material_cost)}</dd>
            <dt className="text-muted">Arbeitskosten</dt>
            <dd className="m-0 text-right tabular-nums">{money(data.labor_cost)}</dd>
            <dt className="text-muted">Gemeinkosten</dt>
            <dd className="m-0 text-right tabular-nums">{money(data.overhead_cost)}</dd>
            <dt className="font-semibold">Selbstkosten gesamt</dt>
            <dd className="m-0 text-right font-semibold tabular-nums">{money(data.total_cost)}</dd>
            <dt className="text-muted">Selbstkosten je Stück</dt>
            <dd className="m-0 text-right tabular-nums">{money(data.cost_per_unit)}</dd>
            <dt className="text-muted">Verkaufspreis netto</dt>
            <dd className="m-0 text-right tabular-nums">{money(data.sell_price_net)}</dd>
            <dt className="text-muted">Deckung je Stück</dt>
            <dd className={`m-0 text-right tabular-nums ${data.margin_per_unit && Number(data.margin_per_unit) < 0 ? "text-warn-text" : ""}`}>
              {money(data.margin_per_unit)}
            </dd>
          </dl>
        </Card>
      </div>

      {canComplete && open && (
        <Card>
          <CardTitle title="Fertigmeldung" />
          <p className="mt-2 mb-0 text-sm text-muted">
            Rohmaterial wird abgebucht (Ist-Mengen), das Endprodukt kommt mit der gemeldeten Menge ins Lager.
          </p>
          <div className="mt-3 grid gap-3 md:grid-cols-3">
            <Field label={`Fertige Menge (Rest ${Number(data.quantity) - Number(data.completed_quantity)})`}>
              {(id) => <Input id={id} inputMode="decimal" value={finishedQty} onChange={(e) => setFinishedQty(e.target.value)} />}
            </Field>
            <Field label="Datum">
              {(id) => <Input id={id} type="date" value={completionDate} onChange={(e) => setCompletionDate(e.target.value)} />}
            </Field>
            <Field label="Notiz">
              {(id) => <Textarea id={id} rows={1} value={notes} onChange={(e) => setNotes(e.target.value)} />}
            </Field>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-3">
            {data.lines.map((l) => (
              <Field
                key={l.id}
                label={`Ist: ${l.kind === "labor" ? "Arbeitszeit" : l.item_name} (${l.unit ?? "h"})`}
              >
                {(id) => (
                  <Input
                    id={id}
                    inputMode="decimal"
                    value={actuals[l.id] ?? ""}
                    onChange={(e) => setActuals((prev) => ({ ...prev, [l.id]: e.target.value }))}
                  />
                )}
              </Field>
            ))}
          </div>
          <ErrorBox message={complete.isError ? complete.error.message : cancelCompletion.isError ? cancelCompletion.error.message : cancelOrder.isError ? cancelOrder.error.message : null} />
          <div className="mt-3 flex justify-end">
            <Button variant="primary" disabled={complete.isPending || !finishedQty} onClick={() => void submitCompletion()}>
              {complete.isPending ? "Bucht …" : "Fertig melden und buchen"}
            </Button>
          </div>
        </Card>
      )}

      {data.completions.length > 0 && (
        <Card>
          <CardTitle title="Fertigmeldungen" />
          <ul className="mt-3 flex list-none flex-col gap-2 p-0">
            {data.completions.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-3 border-b border-line pb-2 last:border-0">
                <span className="tabular-nums">{formatDate(c.completion_date)}: {c.quantity} Stück</span>
                {c.cancelled_at ? (
                  <Badge tone="cancelled">Storniert{c.cancel_reason ? `: ${c.cancel_reason}` : ""}</Badge>
                ) : (
                  canComplete && (
                    <Button variant="ghost" onClick={() => void stornoCompletion(c.id)}>Stornieren</Button>
                  )
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}
