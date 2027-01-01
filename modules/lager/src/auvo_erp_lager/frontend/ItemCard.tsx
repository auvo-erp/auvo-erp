import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  FigureItem,
  formatDate,
  fromInput,
  http,
  Input,
  Link,
  toInput,
  useCan,
} from "@auvo/core";

import { CorrectionForm } from "./CorrectionForm";
import {
  stockFigures,
  formatQty,
  type ItemStock,
  MOVEMENT_LABEL,
  REASON_LABEL,
  type Movement,
  signedQty,
  sourceLink,
  stockState,
  useItemStock,
  useLagerMutation,
} from "./api";

/**
 * Tab „Lager“ auf der Artikelseite (Platz `artikel.item`, seit 0.4 als Tab): Bestand,
 * Mindestbestand, Lagerplatz, Reservierungen, letzte Bewegungen und Korrektur; beim Grundartikel
 * der Bestand je Variante.
 */
export function ItemCard({ id }: { id: string }) {
  const q = useItemStock(id);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.error) return <ErrorBox message={q.error.message} />;
  const data = q.data;
  if (!data) return null;
  if (data.kind === "service") return <p className="m-0 text-muted">Leistungen werden nicht gelagert.</p>;
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle title="Lager" sub={data.kind === "variants" ? "Der Bestand wird je Variante geführt." : undefined} />
      {data.kind === "variants" ? <VariantTable data={data} /> : <Single key={data.item_id} data={data} />}
      <Reservations data={data} />
      <Movements rows={data.movements} />
    </Card>
  );
}

function VariantTable({ data }: { data: ItemStock }) {
  const orders = data.orders_installed;
  return (
    <table className="w-full text-left text-[13px]">
      <thead className="text-[12px] text-muted">
        <tr>
          <th className="pb-1 font-medium">Variante</th>
          <th className="pb-1 font-medium">Lagerplatz</th>
          <th className="pb-1 text-right font-medium">Bestand</th>
          {orders && <th className="pb-1 text-right font-medium">Verfügbar</th>}
          <th className="pb-1 text-right font-medium">Mindestens</th>
        </tr>
      </thead>
      <tbody>
        {data.variants.map((v) => {
          const state = stockState(v.stock, v.min_stock, v.tracked, v.available);
          return (
            <tr key={v.item_id} className="border-t border-line-soft">
              <td className="py-1.5 pr-3">
                <Link to={`/artikel/${v.item_id}`}>{v.variant_label ?? v.number}</Link>
                <span className="ml-2 font-mono text-[12px] text-muted">{v.number}</span>
              </td>
              <td className="py-1.5 pr-3 text-muted">{v.bin ?? "–"}</td>
              <td className={`py-1.5 pr-3 text-right tabular-nums ${state === "ok" ? "" : "font-semibold text-warn-text"}`}>
                {v.tracked ? formatQty(v.stock, data.unit) : <span className="font-normal text-faint">nicht geführt</span>}
              </td>
              {orders && (
                <td className="py-1.5 pr-3 text-right tabular-nums">
                  {v.tracked ? formatQty(v.available) : "–"}
                  {Number(v.reserved) > 0 && <div className="text-[12px] text-muted">{formatQty(v.reserved)} reserviert</div>}
                </td>
              )}
              <td className="py-1.5 text-right text-muted tabular-nums">{v.min_stock === null ? "–" : formatQty(v.min_stock)}</td>
            </tr>
          );
        })}
      </tbody>
      <tfoot>
        <tr className="border-t border-line">
          <td className="pt-1.5 font-semibold" colSpan={2}>
            Zusammen
          </td>
          <td className="pt-1.5 pr-3 text-right font-semibold tabular-nums">{formatQty(data.stock, data.unit)}</td>
          {orders && <td className="pt-1.5 pr-3 text-right font-semibold tabular-nums">{formatQty(data.available)}</td>}
          <td />
        </tr>
      </tfoot>
    </table>
  );
}

function Single({ data }: { data: ItemStock }) {
  const canWrite = useCan("lager.write");
  const [editing, setEditing] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const state = stockState(data.stock, data.min_stock, data.tracked, data.available);
  const orders = data.orders_installed && data.tracked;
  return (
    <div className="flex flex-col gap-4">
      <div className={`grid gap-3 ${orders ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-3"}`}>
        <div>
          <div className="text-[12px] font-semibold text-muted">Bestand</div>
          <div className={`text-xl font-semibold tabular-nums ${state === "ok" ? "" : "text-warn-text"}`}>
            {data.tracked ? formatQty(data.stock, data.unit) : "nicht geführt"}
          </div>
          {state === "below" && <div className="text-[12px] text-warn-text">unter Mindestbestand</div>}
          {state === "negative" && <div className="text-[12px] text-warn-text">negativ: bitte prüfen</div>}
        </div>
        {orders && (
          <div>
            <div className="text-[12px] font-semibold text-muted">Verfügbar</div>
            <div className={`text-xl font-semibold tabular-nums ${Number(data.available) < 0 ? "text-warn-text" : ""}`}>
              {formatQty(data.available, data.unit)}
            </div>
            <div className="text-[12px] text-muted">{formatQty(data.reserved)} reserviert</div>
          </div>
        )}
        <div>
          <div className="text-[12px] font-semibold text-muted">Mindestbestand</div>
          <div className="text-xl font-semibold tabular-nums">{data.min_stock === null ? "–" : formatQty(data.min_stock)}</div>
        </div>
        <div>
          <div className="text-[12px] font-semibold text-muted">Lagerplatz</div>
          <div className="text-xl font-semibold">{data.bin ?? "–"}</div>
        </div>
      </div>
      {data.note && <p className="m-0 text-[13px] text-muted">{data.note}</p>}
      {canWrite && !editing && !correcting && (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setCorrecting(true)}>Umbuchen</Button>
          <Button variant="ghost" onClick={() => setEditing(true)}>
            Lagerangaben ändern
          </Button>
        </div>
      )}
      {editing && <SettingsForm data={data} onDone={() => setEditing(false)} />}
      {correcting && <CorrectionForm itemId={data.item_id} stock={data.stock} unit={data.unit} onDone={() => setCorrecting(false)} />}
    </div>
  );
}

function SettingsForm({ data, onDone }: { data: ItemStock; onDone: () => void }) {
  const [tracked, setTracked] = useState(data.tracked);
  const [min, setMin] = useState(toInput(data.min_stock));
  const [bin, setBin] = useState(data.bin ?? "");
  const [note, setNote] = useState(data.note ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const save = useLagerMutation(() =>
    http.put<ItemStock>(`/api/lager/items/${data.item_id}`, { tracked, min_stock: fromInput(min), bin: bin || null, note: note || null }),
  );

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErrors({});
    try {
      await save.mutateAsync(undefined);
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors({ ...err.fields, form: Object.keys(err.fields).length ? "" : err.message });
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-4">
      <Checkbox label="Bestand führen" checked={tracked} onChange={(e) => setTracked(e.target.checked)} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Mindestbestand" hint="leer = keiner; darunter erscheint der Artikel im Bestellvorschlag" error={errors.min_stock}>
          {(fid) => <Input id={fid} inputMode="decimal" value={min} onChange={(e) => setMin(e.target.value)} />}
        </Field>
        <Field label="Lagerplatz" hint="z. B. Regal A-03" error={errors.bin}>
          {(fid) => <Input id={fid} value={bin} maxLength={60} onChange={(e) => setBin(e.target.value)} />}
        </Field>
      </div>
      <Field label="Notiz" error={errors.note}>
        {(fid) => <Input id={fid} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      {errors.form && <ErrorBox message={errors.form} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Speichern
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

const SOURCE_LABEL: Record<string, string> = {
  "lager.receipt": "Wareneingang",
  "lager.inventory": "Inventur",
  "auftraege.order": "Auftrag",
};

function source(m: Movement) {
  const to = sourceLink(m);
  if (to) return <Link to={to}>{m.source_label ?? SOURCE_LABEL[m.source ?? ""] ?? "Beleg"}</Link>;
  return m.source_label;
}

/** Offene Aufträge und seit 0.48 Vorgänge anderer Module (z. B. Produktion), die den Artikel reservieren. */
function Reservations({ data }: { data: ItemStock }) {
  if (data.reservations.length === 0) return null;
  const variants = new Map(data.variants.map((v) => [v.item_id, v.variant_label ?? v.number]));
  return (
    <div>
      <h3 className="m-0 mb-1 text-[13px] font-semibold text-muted">Reserviert</h3>
      <ul className="m-0 list-none p-0" aria-label="Reservierungen">
        {data.reservations.map((r) => (
          <li
            key={`${r.order_id}-${r.item_id}`}
            className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 text-[13px] last:border-0"
          >
            <span className="min-w-0">
              {r.kind && r.kind !== "Auftrag" && <span className="text-muted">{r.kind} </span>}
              <Link to={r.link ?? `/auftraege/${r.order_id}`}>{r.number ?? r.kind ?? "Auftrag"}</Link>
              {variants.has(r.item_id) && <span className="text-muted"> · {variants.get(r.item_id)}</span>}
              {r.delivery_date && (
                <span className="text-muted">
                  {" "}
                  · {r.kind && r.kind !== "Auftrag" ? "Termin" : "Liefertermin"} {formatDate(r.delivery_date)}
                </span>
              )}
            </span>
            <span className="shrink-0 font-semibold tabular-nums">{formatQty(r.quantity, data.unit)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Movements({ rows }: { rows: Movement[] }) {
  if (rows.length === 0) return <p className="m-0 text-[13px] text-muted">Noch keine Lagerbewegungen.</p>;
  return (
    <div>
      <h3 className="m-0 mb-1 text-[13px] font-semibold text-muted">Letzte Bewegungen</h3>
      <ul className="m-0 list-none p-0" aria-label="Letzte Lagerbewegungen">
        {rows.map((m) => (
          <li key={m.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 text-[13px] last:border-0">
            <span className="min-w-0">
              <span className="text-muted">{formatDate(m.movement_date)}</span> {MOVEMENT_LABEL[m.kind]}
              {source(m) && <> · {source(m)}</>}
              {m.reason_kind && <span className="text-muted"> · {REASON_LABEL[m.reason_kind]}</span>}
              {m.reason && <span className="text-muted"> · {m.reason}</span>}
            </span>
            <span className={`shrink-0 font-semibold tabular-nums ${Number(m.quantity) < 0 ? "text-warn-text" : "text-good-text"}`}>
              {signedQty(m.quantity)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Kennzahlen „Bestand“ und „Verfügbar“ im Kopf der Artikelseite (Platz `artikel.figures`, seit 0.4). */
export function ItemFigures({ id }: { id: string }) {
  const data = useItemStock(id).data;
  if (!data) return null;
  return (
    <>
      {stockFigures(data).map((f) => (
        <FigureItem key={f.label} {...f} />
      ))}
    </>
  );
}
