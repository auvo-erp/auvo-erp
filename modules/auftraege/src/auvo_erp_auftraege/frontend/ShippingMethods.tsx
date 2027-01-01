// Verkauf → Versand → Versandarten (seit 0.89).
import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatMoney,
  fromInput,
  http,
  Input,
  orNull,
  toInput,
  useCan,
} from "@auvo/core";

import { methodHint, type ShippingMethod, useAuftraegeMutation, useShippingMethods } from "./api";

const URL = "/api/auftraege/shipping-methods";
const decimal = (value: string | null | undefined) => (value ? toInput(value.replace(/\.?0+$/, "") || "0") : "");

function MethodForm({ existing, onDone }: { existing?: ShippingMethod; onDone: () => void }) {
  const [f, setF] = useState({
    name: existing?.name ?? "",
    carrier: existing?.carrier ?? "",
    dimensions: existing?.dimensions ?? "",
    max_weight: decimal(existing?.max_weight),
    price: existing?.price ? toInput(existing.price) : "",
    liability: decimal(existing?.liability),
    tracking_url: existing?.tracking_url ?? "",
  });
  const [pickup, setPickup] = useState(existing?.pickup ?? false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useAuftraegeMutation((body: unknown) =>
    existing ? http.patch<ShippingMethod>(`${URL}/${existing.id}`, body) : http.post<ShippingMethod>(URL, body),
  );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await save.mutateAsync({
        name: f.name.trim(),
        carrier: orNull(f.carrier),
        dimensions: orNull(f.dimensions),
        max_weight: fromInput(f.max_weight),
        price: fromInput(f.price),
        liability: fromInput(f.liability),
        tracking_url: orNull(f.tracking_url),
        pickup,
      });
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }
  const field = (key: keyof typeof f, label: string, hint?: string, max = 80) => (
    <Field label={label} error={errors[key]} hint={hint}>
      {(id) => <Input id={id} value={f[key]} maxLength={max} onChange={(e) => setF({ ...f, [key]: e.target.value })} />}
    </Field>
  );

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="grid items-start gap-3 md:grid-cols-3">
        {field("name", "Name")}
        {field("carrier", "Paketdienst", undefined, 40)}
        {field("dimensions", "Maße", "z. B. 60 × 30 × 15 cm")}
        {field("max_weight", "Höchstgewicht (kg)")}
        {field("price", "Übliches Porto (€)")}
        {field("liability", "Haftung (€)", "0 = keine")}
      </div>
      {field("tracking_url", "Adresse zur Sendungsverfolgung", "mit {nummer} an der Stelle der Sendungsnummer", 300)}
      <Checkbox label="Der Kunde holt ab (kein Paket)" checked={pickup} onChange={(e) => setPickup(e.target.checked)} />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          {existing ? "Speichern" : "Anlegen"}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

export function ShippingMethods() {
  const canWrite = useCan("auftraege.write");
  const [archived, setArchived] = useState(false);
  const methods = useShippingMethods(archived);
  const [editing, setEditing] = useState<string | null>(null);
  const archive = useAuftraegeMutation(({ id, value }: { id: string; value: boolean }) =>
    http.patch<ShippingMethod>(`${URL}/${id}`, { archived: value }),
  );

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Versandarten</h1>
        <p className="mt-1 mb-0 text-muted">Vorbelegt mit den Onlinepreisen von Deutsche Post und DHL ab Januar 2027. Preisänderungen hier nachtragen.</p>
      </div>
      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle title={archived ? "Alle Versandarten" : "Versandarten"} />
          <div className="flex flex-wrap items-center gap-3">
            <Checkbox label="Archivierte anzeigen" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
            {canWrite && editing !== "neu" && <Button onClick={() => setEditing("neu")}>Neue Versandart</Button>}
          </div>
        </div>
        <ErrorBox message={methods.error?.message ?? archive.error?.message} />
        {editing === "neu" && <MethodForm onDone={() => setEditing(null)} />}
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {methods.data?.map((m) =>
            editing === m.id ? (
              <li key={m.id}>
                <MethodForm existing={m} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li key={m.id} className="flex flex-wrap items-start justify-between gap-3 border-t border-line-soft pt-2">
                <div className="min-w-0">
                  <div className="font-semibold">
                    {m.name}
                    {m.carrier && <span className="text-[12px] font-normal text-muted"> · {m.carrier}</span>}
                    {m.price && <span className="font-normal"> · {formatMoney(m.price)}</span>}
                    {m.option_code && <span className="text-[12px] font-normal text-muted"> · Label über Sendcloud</span>}
                    {m.archived_at && <span className="text-[12px] font-normal text-warn-text"> · archiviert</span>}
                  </div>
                  <p className="m-0 text-[12.5px] text-muted">{methodHint(m)}</p>
                </div>
                {canWrite && (
                  <div className="flex gap-2">
                    <Button variant="ghost" aria-label={`${m.name} bearbeiten`} onClick={() => setEditing(m.id)}>
                      Bearbeiten
                    </Button>
                    <Button
                      variant="ghost"
                      aria-label={`${m.name} ${m.archived_at ? "wiederherstellen" : "archivieren"}`}
                      onClick={() => archive.mutate({ id: m.id, value: !m.archived_at })}
                    >
                      {m.archived_at ? "Wiederherstellen" : "Archivieren"}
                    </Button>
                  </div>
                )}
              </li>
            ),
          )}
        </ul>
      </Card>
    </div>
  );
}
