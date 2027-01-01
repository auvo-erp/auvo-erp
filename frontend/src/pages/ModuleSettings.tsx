import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { useCan } from "../api/auth";
import {
  ApiError,
  type ModuleSettings as Settings,
  type SettingField,
  useModuleJobs,
  useModules,
  useModuleSettings,
  useSaveModuleSettings,
} from "../api/client";
import { Button, Checkbox, ErrorBox, Field, Input, Select, Textarea } from "../components/form";
import { Card, CardTitle } from "../components/ui";

/** Einstellungen eines Moduls im eigenen Mandanten: Formular aus den Angaben des Moduls. */
export function ModuleSettings() {
  const { id = "" } = useParams();
  const modules = useModules();
  const info = modules.data?.find((m) => m.id === id);
  // erst die Modulliste abwarten; ohne Angaben zum Modul wie bisher die Einstellungen laden
  const hasSettings = info ? info.settings : modules.isFetched;
  const { data, error, isLoading } = useModuleSettings(id, hasSettings);
  const name = data?.name ?? info?.name ?? "";
  return (
    <div className="flex flex-col gap-4">
      <Link to="/system/module" className="inline-flex items-center gap-1 text-[13px] text-muted hover:text-text">
        <ArrowLeft size={14} aria-hidden="true" /> Module
      </Link>
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Einstellungen {name ? `– ${name}` : ""}</h1>
        <p className="mt-1 mb-0 text-muted">Gelten nur für diesen Mandanten.</p>
      </div>
      {hasSettings && <ErrorBox message={error?.message} />}
      {(modules.isLoading || (hasSettings && isLoading)) && <p className="text-muted">Lädt …</p>}
      {data && <SettingsEditor key={id} existing={data} />}
      {info?.jobs && <JobsCard id={id} />}
    </div>
  );
}

function every(seconds: number): string {
  if (seconds % 86400 === 0) return seconds === 86400 ? "täglich" : `alle ${seconds / 86400} Tage`;
  if (seconds % 3600 === 0) return seconds === 3600 ? "stündlich" : `alle ${seconds / 3600} Stunden`;
  return seconds === 60 ? "jede Minute" : `alle ${Math.round(seconds / 60)} Minuten`;
}

function when(value: string | null): string {
  if (!value) return "–";
  return new Date(value).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}

/** Hintergrundaufgaben des Moduls (Worker) mit letztem Lauf und Fehler. */
function JobsCard({ id }: { id: string }) {
  const jobs = useModuleJobs(id, true);
  return (
    <Card>
      <CardTitle title="Hintergrundaufgaben" sub="Laufen im Worker-Dienst; die Anzeige aktualisiert sich selbst." />
      <ErrorBox message={jobs.error?.message} />
      {jobs.data && (
        <table className="mt-3 w-full border-collapse text-[13px]">
          <thead>
            <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="py-1.5 font-semibold">AUFGABE</th>
              <th className="py-1.5 font-semibold">ABSTAND</th>
              <th className="py-1.5 font-semibold">LETZTER LAUF</th>
              <th className="py-1.5 font-semibold">ERGEBNIS</th>
            </tr>
          </thead>
          <tbody>
            {jobs.data.map((j) => (
              <tr key={j.key} className="border-t border-line-soft align-top">
                <td className="py-2 pr-3 font-semibold">{j.label}</td>
                <td className="py-2 pr-3 text-muted">{every(j.every_seconds)}</td>
                <td className="py-2 pr-3 text-muted">{j.running ? "läuft gerade" : when(j.started_at)}</td>
                <td className="py-2">
                  {j.error ? (
                    <span className="text-warn-text">
                      Fehler: {j.error}
                      {j.last_success_at && (
                        <span className="block text-[12px] text-faint">zuletzt erfolgreich {when(j.last_success_at)}</span>
                      )}
                    </span>
                  ) : j.started_at ? (
                    <span>{j.result == null ? "erledigt" : `erledigt (${j.result})`}</span>
                  ) : (
                    <span className="text-muted">noch nicht gelaufen</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

type Form = Record<string, string | boolean>;

function toForm(s: Settings): Form {
  const form: Form = {};
  for (const f of s.fields) {
    const v = s.values[f.key];
    form[f.key] = f.type === "boolean" ? v === true : f.type === "secret" || v == null ? "" : String(v);
  }
  return form;
}

/** Nur geänderte Felder; Dezimalzahlen mit Komma werden umgewandelt. */
export function changedValues(fields: SettingField[], start: Form, form: Form, remove: string[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    if (f.type === "secret") {
      if (remove.includes(f.key)) out[f.key] = null;
      else if (form[f.key] !== "") out[f.key] = form[f.key];
      continue;
    }
    if (form[f.key] === start[f.key]) continue;
    const v = form[f.key];
    out[f.key] = typeof v === "string" && f.type === "decimal" ? v.trim().replace(",", ".") : typeof v === "string" ? v.trim() : v;
  }
  return out;
}

function SettingsEditor({ existing }: { existing: Settings }) {
  const canManage = useCan("system.modules.manage");
  const [start, setStart] = useState<Form>(() => toForm(existing));
  const [form, setForm] = useState<Form>(start);
  const [remove, setRemove] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const save = useSaveModuleSettings(existing.module);
  const err = save.error instanceof ApiError ? save.error : null;
  const fieldError = (key: string) => err?.fields[`values.${key}`];
  const generalError = err && !Object.keys(err.fields).some((k) => k.startsWith("values.")) ? err.message : null;
  const changes = changedValues(existing.fields, start, form, remove);
  const dirty = Object.keys(changes).length > 0;

  function set(key: string, value: string | boolean) {
    setSaved(false);
    setForm({ ...form, [key]: value });
  }

  function submit() {
    save.mutate(changes, {
      onSuccess: (data) => {
        const next = toForm(data);
        setStart(next);
        setForm(next);
        setRemove([]);
        setSaved(true);
      },
    });
  }

  function control(f: SettingField) {
    const hint = f.description || undefined;
    const value = form[f.key];
    if (f.type === "boolean") {
      return (
        <div key={f.key} className="flex flex-col gap-1">
          <Checkbox
            label={f.label}
            checked={value === true}
            disabled={!canManage}
            onChange={(e) => set(f.key, e.target.checked)}
          />
          {hint && <span className="text-[12px] text-faint">{hint}</span>}
          {fieldError(f.key) && <span className="text-[12px] text-warn-text">{fieldError(f.key)}</span>}
        </div>
      );
    }
    if (f.type === "secret") {
      const isSet = existing.secrets_set.includes(f.key) && !remove.includes(f.key);
      return (
        <div key={f.key} className="flex flex-wrap items-start gap-3">
          <Field
            className="min-w-[260px] flex-1"
            label={f.label}
            error={fieldError(f.key)}
            hint={[hint, isSet ? "Gesetzt. Leer lassen, um es zu behalten." : "Nicht gesetzt."].filter(Boolean).join(" ")}
          >
            {(id) => (
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                value={String(value)}
                disabled={!canManage}
                onChange={(e) => set(f.key, e.target.value)}
              />
            )}
          </Field>
          {isSet && canManage && (
            <div className="pt-[26px]">
              <Button
                variant="ghost"
                onClick={() => {
                  setSaved(false);
                  setRemove([...remove, f.key]);
                  set(f.key, "");
                }}
              >
                Entfernen
              </Button>
            </div>
          )}
        </div>
      );
    }
    return (
      <Field key={f.key} label={f.label} error={fieldError(f.key)} hint={hint}>
        {(id) =>
          f.type === "select" ? (
            <Select id={id} value={String(value)} disabled={!canManage} onChange={(e) => set(f.key, e.target.value)}>
              {f.nullable && <option value="">–</option>}
              {f.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </Select>
          ) : f.type === "textarea" ? (
            <Textarea id={id} value={String(value)} disabled={!canManage} onChange={(e) => set(f.key, e.target.value)} />
          ) : (
            <Input
              id={id}
              value={String(value)}
              inputMode={f.type === "integer" ? "numeric" : f.type === "decimal" ? "decimal" : undefined}
              disabled={!canManage}
              onChange={(e) => set(f.key, e.target.value)}
            />
          )
        }
      </Field>
    );
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <Card>
        <CardTitle title={existing.name} sub="Leere Felder gelten mit dem Standardwert des Moduls" />
        <div className="mt-3 flex max-w-[640px] flex-col gap-4">{existing.fields.map(control)}</div>
      </Card>
      {existing.page && (
        <p className="m-0 text-muted">
          Weitere Einstellungen auf der{" "}
          <Link to={`/${existing.page}`} className="text-blue">
            Seite des Moduls
          </Link>
          .
        </p>
      )}
      <ErrorBox message={generalError} />
      {canManage && (
        <div className="flex items-center gap-3">
          <Button variant="primary" type="submit" disabled={!dirty || save.isPending}>
            Speichern
          </Button>
          {saved && !dirty && (
            <span role="status" className="text-muted">
              Gespeichert.
            </span>
          )}
        </div>
      )}
    </form>
  );
}
