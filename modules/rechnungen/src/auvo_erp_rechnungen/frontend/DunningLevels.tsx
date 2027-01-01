import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  FieldAction,
  formatDate,
  http,
  Input,
  Textarea,
  useCan,
  useDialog,
} from "@auvo/core";

import { type BaseRate, type DunningLevel, levelsPayload, useBaseRates, useDunningLevels, useRechnungenMutation } from "./api";

export function DunningLevels() {
  const levels = useDunningLevels();
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Mahnstufen</h1>
        <p className="mt-1 mb-0 text-muted">
          Stufe 1 folgt nach den angegebenen Tagen ab Fälligkeit, jede weitere nach den Tagen ab der vorigen Mahnung.
          Verzugszinsen laufen ab dem Tag nach der ersten Mahnung: 5 Prozentpunkte über dem Basiszinssatz bei
          Privatkunden, 9 bei Firmen (§ 288 BGB).
        </p>
      </div>
      {levels.isError && <ErrorBox message={levels.error.message} />}
      {levels.data && <LevelsEditor key={levels.dataUpdatedAt} existing={levels.data} />}
      <BaseRates />
    </div>
  );
}

const NEW_LEVEL: Omit<DunningLevel, "level"> = {
  name: "",
  days: 14,
  deadline_days: 7,
  fee: "0.00",
  interest: true,
  flat_fee: false,
  intro: null,
  closing: null,
};

function LevelsEditor({ existing }: { existing: DunningLevel[] }) {
  const canEdit = useCan("rechnungen.dunning");
  const [levels, setLevels] = useState(existing);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const save = useRechnungenMutation((body: unknown) => http.put<DunningLevel[]>("/api/rechnungen/dunning-levels", body));

  function change(index: number, values: Partial<DunningLevel>) {
    setSaved(false);
    setLevels((prev) => prev.map((x, i) => (i === index ? { ...x, ...values } : x)));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await save.mutateAsync(levelsPayload(levels));
      setSaved(true);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      <fieldset disabled={!canEdit} className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
        {levels.map((lv, i) => {
          const err = (name: string) => errors[`${i}.${name}`];
          return (
            <Card key={lv.id ?? `neu-${i}`} className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-2">
                <CardTitle title={`Stufe ${i + 1}${lv.name ? `: ${lv.name}` : ""}`} />
                {i === levels.length - 1 && levels.length > 1 && (
                  <Button
                    variant="ghost"
                    aria-label={`Stufe ${i + 1} entfernen`}
                    onClick={() => setLevels((prev) => prev.slice(0, -1))}
                  >
                    <Trash2 size={15} aria-hidden="true" />
                  </Button>
                )}
              </div>
              <div className="grid items-start gap-3 md:grid-cols-[1fr_150px_150px_150px]">
                <Field label="Bezeichnung" error={err("name")}>
                  {(id) => <Input id={id} value={lv.name} maxLength={100} onChange={(e) => change(i, { name: e.target.value })} />}
                </Field>
                <Field label={i === 0 ? "Tage nach Fälligkeit" : "Tage nach voriger"} error={err("days")}>
                  {(id) => (
                    <Input id={id} type="number" min={0} value={lv.days} onChange={(e) => change(i, { days: Number(e.target.value) })} />
                  )}
                </Field>
                <Field label="Neue Frist (Tage)" error={err("deadline_days")}>
                  {(id) => (
                    <Input
                      id={id}
                      type="number"
                      min={0}
                      value={lv.deadline_days}
                      onChange={(e) => change(i, { deadline_days: Number(e.target.value) })}
                    />
                  )}
                </Field>
                <Field label="Mahngebühr (€)" error={err("fee")}>
                  {(id) => (
                    <Input id={id} inputMode="decimal" value={lv.fee} onChange={(e) => change(i, { fee: e.target.value.replace(",", ".") })} />
                  )}
                </Field>
              </div>
              <div className="flex flex-wrap gap-5">
                <Checkbox label="Verzugszinsen berechnen" checked={lv.interest} onChange={(e) => change(i, { interest: e.target.checked })} />
                <Checkbox
                  label="Pauschale 40 € (nur Firmen, § 288 Abs. 5 BGB)"
                  checked={lv.flat_fee}
                  onChange={(e) => change(i, { flat_fee: e.target.checked })}
                />
              </div>
              <div className="grid items-start gap-3 md:grid-cols-2">
                <Field label="Einleitung" error={err("intro")}>
                  {(id) => <Textarea id={id} rows={3} value={lv.intro ?? ""} onChange={(e) => change(i, { intro: e.target.value })} />}
                </Field>
                <Field label="Schlusstext" error={err("closing")}>
                  {(id) => <Textarea id={id} rows={3} value={lv.closing ?? ""} onChange={(e) => change(i, { closing: e.target.value })} />}
                </Field>
              </div>
            </Card>
          );
        })}
      </fieldset>
      <ErrorBox message={message} />
      {canEdit && (
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="primary" disabled={save.isPending}>
            Stufen speichern
          </Button>
          {levels.length < 9 && (
            <Button variant="ghost" onClick={() => setLevels((prev) => [...prev, { ...NEW_LEVEL, level: prev.length + 1 }])}>
              <Plus size={15} aria-hidden="true" /> Stufe hinzufügen
            </Button>
          )}
          {saved && (
            <span role="status" className="text-muted">
              Gespeichert.
            </span>
          )}
        </div>
      )}
    </form>
  );
}

function BaseRates() {
  const dialog = useDialog();
  const canEdit = useCan("rechnungen.dunning");
  const rates = useBaseRates();
  const [validFrom, setValidFrom] = useState("");
  const [rate, setRate] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const add = useRechnungenMutation((body: unknown) => http.post<BaseRate>("/api/rechnungen/base-rates", body));
  const remove = useRechnungenMutation((id: string) => http.del(`/api/rechnungen/base-rates/${id}`));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await add.mutateAsync({ valid_from: validFrom, rate: rate.replace(",", ".") });
      setValidFrom("");
      setRate("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  async function doRemove(r: BaseRate) {
    if (!(await dialog.confirm({ title: `Basiszinssatz ab ${formatDate(r.valid_from)} löschen?`, confirmLabel: "Löschen", danger: true })))
      return;
    setMessage(null);
    try {
      await remove.mutateAsync(r.id);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Basiszinssatz (§ 247 BGB)"
        sub="Die Bundesbank gibt ihn zum 1. Januar und 1. Juli bekannt; neue Werte hier eintragen."
      />
      {rates.isError && <ErrorBox message={rates.error.message} />}
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {rates.data
          ?.slice()
          .reverse()
          .map((r) => (
            <li key={r.id} className="flex items-center gap-3">
              <span className="w-32 text-muted">ab {formatDate(r.valid_from)}</span>
              <span className="font-semibold tabular-nums">{r.rate.replace(".", ",")} %</span>
              {canEdit && (
                <Button variant="ghost" aria-label={`Basiszinssatz ab ${formatDate(r.valid_from)} löschen`} onClick={() => doRemove(r)}>
                  <Trash2 size={14} aria-hidden="true" />
                </Button>
              )}
            </li>
          ))}
      </ul>
      {canEdit && (
        <form onSubmit={submit} className="grid items-start gap-3 md:grid-cols-[200px_150px_auto]" noValidate>
          <Field label="Gültig ab" error={errors.valid_from}>
            {(id) => <Input id={id} type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />}
          </Field>
          <Field label="Satz (%)" error={errors.rate}>
            {(id) => <Input id={id} inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />}
          </Field>
          <FieldAction>
            <Button type="submit" disabled={add.isPending || !validFrom || !rate}>
              <Plus size={15} aria-hidden="true" /> Eintragen
            </Button>
          </FieldAction>
        </form>
      )}
      <ErrorBox message={message} />
    </Card>
  );
}
