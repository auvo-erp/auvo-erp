import { useState } from "react";

import { ApiError, Button, Checkbox, ErrorBox, Field, formatMoney, fromInput, Input, Select, toInput } from "@auvo/core";

import { type Config, type Interval, type Method, type Overview, useSaveConfig } from "./api";

/** Versteuerung, Zeitraum und Dauerfristverlängerung ab einem Jahr. */
export function ConfigForm({ data, onDone }: { data: Overview; onDone?: () => void }) {
  const save = useSaveConfig(data.year);
  const saved = data.config;
  const [method, setMethod] = useState<Method | "">(saved?.method ?? "");
  const [interval, setInterval] = useState<Interval | "">(saved?.interval ?? "");
  const [extension, setExtension] = useState(saved?.extension ?? false);
  const [special, setSpecial] = useState(saved?.special_prepayment ? toInput(saved.special_prepayment) : "");
  const fields = save.error instanceof ApiError ? save.error.fields : {};
  const prepays = extension && interval === "month";
  return (
    <form
      className="mt-3 flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!method || !interval) return;
        const body: Config = {
          method,
          interval,
          extension: extension && interval !== "none",
          special_prepayment: prepays && special.trim() ? (fromInput(special) ?? special) : null,
        };
        save.mutate(body, { onSuccess: onDone });
      }}
    >
      <div className="grid items-start gap-3 md:grid-cols-2">
        <Field label="Versteuerung" error={fields.method} hint="Steht im Fragebogen zur steuerlichen Erfassung oder im Bescheid des Finanzamts">
          {(id) => (
            <Select id={id} value={method} onChange={(e) => setMethod(e.target.value as Method)}>
              <option value="">Bitte wählen …</option>
              <option value="ist">Ist: wenn der Kunde bezahlt (vereinnahmte Entgelte)</option>
              <option value="soll">Soll: wenn die Leistung erbracht ist (vereinbarte Entgelte)</option>
            </Select>
          )}
        </Field>
        <Field label="Abgabe" error={fields.interval} hint="Mehr als 9.000 € Umsatzsteuer im Vorjahr: monatlich. Im Zweifel gilt, was das Finanzamt mitteilt">
          {(id) => (
            <Select id={id} value={interval} onChange={(e) => setInterval(e.target.value as Interval)}>
              <option value="">Bitte wählen …</option>
              <option value="month">monatlich</option>
              <option value="quarter">vierteljährlich</option>
              <option value="none">keine, vom Finanzamt befreit</option>
            </Select>
          )}
        </Field>
      </div>
      {interval !== "none" && (
        <Checkbox label="Dauerfristverlängerung (ein Monat mehr Zeit)" checked={extension} onChange={(e) => setExtension(e.target.checked)} />
      )}
      {prepays && (
        <Field
          label={`Sondervorauszahlung ${data.year} (€)`}
          error={fields.special_prepayment}
          hint={
            data.suggested_prepayment
              ? `Ein Elftel der Vorauszahlungen ${data.year - 1}: ${formatMoney(data.suggested_prepayment)}. Wird im Dezember abgezogen`
              : `Ein Elftel der Vorauszahlungen ${data.year - 1}, anzumelden bis 10. Februar. Wird im Dezember abgezogen`
          }
        >
          {(id) => <Input id={id} value={special} inputMode="decimal" className="max-w-48" onChange={(e) => setSpecial(e.target.value)} />}
        </Field>
      )}
      <p className="m-0 text-[12.5px] text-muted">Gilt ab {data.year}, bis du für ein späteres Jahr etwas anderes festlegst.</p>
      {save.error && Object.keys(fields).length === 0 && <ErrorBox message={save.error.message} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending || !method || !interval}>
          Speichern
        </Button>
        {onDone && (
          <Button variant="ghost" onClick={onDone}>
            Abbrechen
          </Button>
        )}
      </div>
    </form>
  );
}
