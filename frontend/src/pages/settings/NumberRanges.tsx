import { useState } from "react";

import { ApiError } from "../../api/http";
import type { NumberRange } from "../../api/settings";
import { useNumberRanges, useUpdateNumberRange } from "../../api/settings";
import { Button, ErrorBox, Field, FieldAction, Input } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

export function NumberRanges() {
  const { data, isLoading, error } = useNumberRanges();

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Nummernkreise</h1>
        <p className="mt-1 mb-0 text-muted">
          Format und Startwert der Nummern. Platzhalter: <code>{"{jahr}"}</code>, <code>{"{monat}"}</code> und genau
          einmal <code>{"{nr}"}</code>, mit fester Stellenzahl z. B. <code>{"{nr:05}"}</code>. Der Zähler läuft über
          den Jahreswechsel weiter.
        </p>
      </div>
      <ErrorBox message={error?.message} />
      {isLoading && <p className="text-muted">Lädt …</p>}
      {data?.map((range) => (
        <RangeEditor key={`${range.key}:${range.format}:${range.next_value}`} range={range} />
      ))}
    </div>
  );
}

function RangeEditor({ range }: { range: NumberRange }) {
  const [format, setFormat] = useState(range.format);
  const [start, setStart] = useState(String(range.next_value));
  const update = useUpdateNumberRange(range.key);
  const fieldErrors = update.error instanceof ApiError ? update.error.fields : {};
  const changed = format !== range.format || (!range.used && start !== String(range.next_value));

  function save() {
    const body: { format?: string; next_value?: number } = {};
    if (format !== range.format) body.format = format;
    if (!range.used && start !== String(range.next_value)) body.next_value = Number(start);
    update.mutate(body);
  }

  return (
    <Card>
      <CardTitle title={range.label} sub={`Nächste Nummer: ${range.preview}`} />
      <form
        className="flex flex-wrap items-start gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <Field label="Format" error={fieldErrors.format} className="min-w-56 flex-1">
          {(id) => <Input id={id} value={format} maxLength={50} onChange={(e) => setFormat(e.target.value)} />}
        </Field>
        <Field
          label="Nächster Zähler"
          error={fieldErrors.next_value}
          hint={range.used ? "Schon Nummern vergeben: läuft lückenlos weiter" : "z. B. Fortsetzung aus Dolibarr"}
          className="w-56"
        >
          {(id) => (
            <Input
              id={id}
              type="number"
              min={1}
              value={start}
              disabled={range.used}
              onChange={(e) => setStart(e.target.value)}
            />
          )}
        </Field>
        <FieldAction>
          <Button type="submit" variant="primary" disabled={!changed || update.isPending}>
            Speichern
          </Button>
        </FieldAction>
      </form>
      {update.error && !Object.keys(fieldErrors).length && <ErrorBox message={update.error.message} />}
    </Card>
  );
}
