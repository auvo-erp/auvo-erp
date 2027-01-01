import { type FormEvent, useState } from "react";

import { ApiError, Button, Checkbox, ErrorBox, Field, Input, Select, Textarea } from "@auvo/core";

import { type Asset, type AssetInput, type Candidate, DISPOSALS, type Group, GROUPS, type Method, METHODS, toDecimal, useSaveAsset } from "./api";

const german = (v: string | null | undefined) => (v ?? "").replace(".", ",");

/** Anlagegut anlegen (leer oder aus einer Eingangsrechnung) oder ändern. */
export function AssetForm({
  year,
  smallBusiness,
  asset,
  candidate,
  onDone,
}: {
  year: number;
  smallBusiness: boolean;
  asset?: Asset;
  candidate?: Candidate;
  onDone: () => void;
}) {
  const from = asset ?? candidate;
  const [name, setName] = useState(from?.name ?? "");
  const [group, setGroup] = useState<Group>(from?.group ?? "andere");
  const [acquired, setAcquired] = useState(from?.acquired_on ?? "");
  const [contributed, setContributed] = useState(asset?.contributed ?? false);
  const [cost, setCost] = useState(german(from?.cost));
  const [method, setMethod] = useState<Method>(asset?.method ?? "linear");
  const [life, setLife] = useState(asset?.life_years ? String(asset.life_years) : "");
  const [openingYear, setOpeningYear] = useState(asset?.opening_year ? String(asset.opening_year) : "");
  const [openingValue, setOpeningValue] = useState(german(asset?.opening_value));
  const [special, setSpecial] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(asset?.special ?? {}).map(([y, v]) => [y, german(v)])),
  );
  const [disposedOn, setDisposedOn] = useState(asset?.disposed_on ?? "");
  const [disposal, setDisposal] = useState<keyof typeof DISPOSALS>(asset?.disposal ?? "sold");
  const [supplier, setSupplier] = useState(from?.supplier ?? "");
  const [serial, setSerial] = useState(asset?.serial_number ?? "");
  const [note, setNote] = useState(asset?.note ?? "");
  const [more, setMore] = useState(!!asset && (asset.opening_year !== null || Object.keys(asset.special).length > 0));
  const save = useSaveAsset(year);
  const fields = save.error instanceof ApiError ? save.error.fields : {};

  const firstYear = Number(acquired.slice(0, 4));
  const specialYears = firstYear >= 1980 ? [0, 1, 2, 3, 4].map((n) => String(firstYear + n)) : [];
  const net = Number(toDecimal(cost)) / (smallBusiness ? 1.19 : 1);
  const lowValue = net > 0 && net <= 800 && group !== "immateriell";
  const old = firstYear > 0 && firstYear < year;

  function submit(e: FormEvent) {
    e.preventDefault();
    const body: AssetInput = {
      name: name.trim(),
      group,
      acquired_on: acquired,
      contributed,
      cost: toDecimal(cost),
      method,
      life_years: method === "full" || !life.trim() ? null : Number(life),
      opening_year: openingYear.trim() ? Number(openingYear) : null,
      opening_value: openingValue.trim() ? toDecimal(openingValue) : null,
      special: Object.fromEntries(
        Object.entries(special)
          .filter(([y, v]) => specialYears.includes(y) && v.trim())
          .map(([y, v]) => [y, toDecimal(v)]),
      ),
      disposed_on: disposedOn || null,
      disposal: disposedOn ? disposal : null,
      invoice_id: asset?.invoice_id ?? candidate?.invoice_id ?? null,
      supplier: supplier.trim() || null,
      serial_number: serial.trim() || null,
      note: note.trim() || null,
    };
    save.mutate({ id: asset?.id, body }, { onSuccess: onDone });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="font-semibold">{asset ? `${asset.name} bearbeiten` : "Anlagegut aufnehmen"}</div>
      <div className="grid items-start gap-3 md:grid-cols-[2fr_1.4fr_170px_170px]">
        <Field label="Bezeichnung" error={fields.name}>
          {(id) => <Input id={id} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Gruppe" error={fields.group}>
          {(id) => (
            <Select id={id} value={group} onChange={(e) => setGroup(e.target.value as Group)}>
              {Object.entries(GROUPS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={contributed ? "Eingelegt am" : "Angeschafft am"} error={fields.acquired_on} hint="Tag der Lieferung">
          {(id) => <Input id={id} type="date" value={acquired} onChange={(e) => setAcquired(e.target.value)} />}
        </Field>
        <Field
          label={contributed ? "Einlagewert (€)" : "Kaufpreis (€)"}
          error={fields.cost}
          hint={smallBusiness ? "Brutto, mit Versand und Montage" : "Netto, mit Versand und Montage"}
        >
          {(id) => <Input id={id} value={cost} inputMode="decimal" onChange={(e) => setCost(e.target.value)} />}
        </Field>
      </div>
      {lowValue && (
        <p className="m-0 text-[12.5px] text-muted">
          Bis 800 € netto geht der Sofortabzug als geringwertiges Wirtschaftsgut: Rechnung auf Konto 4855 buchen, dann hier nicht aufnehmen.
        </p>
      )}
      <Checkbox
        label="War vorher privat (Einlage): Es zählt der Wert bei der Einlage, nicht der frühere Kaufpreis"
        checked={contributed}
        onChange={(e) => setContributed(e.target.checked)}
      />
      <div className="grid items-start gap-3 md:grid-cols-[1.4fr_1fr_1.4fr_1fr]">
        <Field
          label="Abschreibung"
          error={fields.method}
          hint={method === "degressive" ? "Höchster zulässiger Satz, später automatisch linear" : undefined}
        >
          {(id) => (
            <Select id={id} value={method} onChange={(e) => setMethod(e.target.value as Method)}>
              {Object.entries(METHODS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {method !== "full" && (
          <Field label="Nutzungsdauer (Jahre)" error={fields.life_years} hint="Laut amtlicher AfA-Tabelle">
            {(id) => <Input id={id} value={life} inputMode="numeric" maxLength={2} onChange={(e) => setLife(e.target.value.replace(/\D/g, ""))} />}
          </Field>
        )}
        <Field label="Lieferant" error={fields.supplier}>
          {(id) => <Input id={id} value={supplier} maxLength={200} onChange={(e) => setSupplier(e.target.value)} />}
        </Field>
        <Field label="Seriennummer" error={fields.serial_number}>
          {(id) => <Input id={id} value={serial} maxLength={100} onChange={(e) => setSerial(e.target.value)} />}
        </Field>
      </div>

      {(more || old) && (
        <div className="grid items-start gap-3 md:grid-cols-[220px_220px_1fr]">
          <Field label="Übernahme zum 1.1. des Jahres" error={fields.opening_year} hint="Nur bei älteren Käufen">
            {(id) => (
              <Input id={id} value={openingYear} inputMode="numeric" maxLength={4} onChange={(e) => setOpeningYear(e.target.value.replace(/\D/g, ""))} />
            )}
          </Field>
          <Field label="Buchwert an diesem Tag (€)" error={fields.opening_value}>
            {(id) => <Input id={id} value={openingValue} inputMode="decimal" onChange={(e) => setOpeningValue(e.target.value)} />}
          </Field>
          <p className="m-0 text-[12.5px] text-muted md:pt-6">
            Der Buchwert muss zur letzten Steuererklärung passen. Waren die Kosten schon ganz abgesetzt (auch als Raten), hier 0 eintragen.
          </p>
        </div>
      )}
      {more && group !== "immateriell" && specialYears.length > 0 && (
        <div>
          <div className="mb-1 text-[12.5px] font-semibold text-muted">Sonderabschreibung nach § 7g Abs. 5 EStG (€)</div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            {specialYears.map((y) => (
              <Field key={y} label={y}>
                {(id) => <Input id={id} value={special[y] ?? ""} inputMode="decimal" onChange={(e) => setSpecial({ ...special, [y]: e.target.value })} />}
              </Field>
            ))}
          </div>
          <p className="mt-1 mb-0 text-[12.5px] text-muted">
            Freiwillig zusätzlich, zusammen höchstens 40 % des Kaufpreises (Kauf vor 2024: 20 %). Voraussetzungen: Gewinn im Jahr vor dem Kauf
            höchstens 200.000 € und mindestens 90 % betriebliche Nutzung.
          </p>
          {fields.special && <div className="text-[12px] text-warn-text">{fields.special}</div>}
        </div>
      )}

      {asset && (
        <div className="grid items-start gap-3 md:grid-cols-[170px_200px_1fr]">
          <Field label="Abgang am" error={fields.disposed_on}>
            {(id) => <Input id={id} type="date" value={disposedOn} onChange={(e) => setDisposedOn(e.target.value)} />}
          </Field>
          {disposedOn && (
            <>
              <Field label="Art des Abgangs" error={fields.disposal}>
                {(id) => (
                  <Select id={id} value={disposal} onChange={(e) => setDisposal(e.target.value as keyof typeof DISPOSALS)}>
                    {Object.entries(DISPOSALS).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {disposal !== "scrapped" && (
                <p className="m-0 text-[12.5px] text-muted md:pt-6">
                  {disposal === "sold" ? "Der Verkaufspreis" : "Der aktuelle Wert"} gehört zusätzlich als Einnahme in Zeile 19 der EÜR.
                </p>
              )}
            </>
          )}
        </div>
      )}
      <Field label="Notiz" error={fields.note}>
        {(id) => <Textarea id={id} rows={2} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      {save.error && <ErrorBox message={save.error.message} />}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending || !name.trim() || !acquired || !cost.trim()}>
          Speichern
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
        {!more && (
          <Button variant="ghost" onClick={() => setMore(true)}>
            Sonderabschreibung und Übernahme
          </Button>
        )}
      </div>
    </form>
  );
}
