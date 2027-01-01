import { Archive, ArchiveRestore, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import {
  FIELD_TYPE_LABEL,
  type FieldConfig,
  type FieldDefinition,
  type FieldDefinitionInput,
  type FieldOption,
  type FieldType,
  LEGAL_BASIS_LABEL,
  type LegalBasis,
  SENSITIVITY_LABEL,
  type Sensitivity,
  useCreateField,
  useFieldDefinition,
  useFieldEntities,
  useUpdateField,
} from "../../api/fields";
import { ApiError } from "../../api/http";
import { type CustomEdits, CustomFieldInput, customPayload, DEFAULT_GROUP, inputValue } from "../../components/CustomFields";
import { Button, Checkbox, ErrorBox, Field, FieldAction, Input, orNull, Select, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

const TEXT_TYPES: FieldType[] = ["text", "textarea"];
const NUMBER_TYPES: FieldType[] = ["integer", "decimal", "currency", "percent"];
const OPTION_TYPES: FieldType[] = ["select", "multiselect"];
const SEARCHABLE_TYPES: FieldType[] = ["text", "textarea", "email", "phone", "url"];

type OptionRow = FieldOption & { saved: boolean; keyTouched: boolean };

type FormState = {
  entity: string;
  key: string;
  keyTouched: boolean;
  label: string;
  help_text: string;
  field_type: FieldType;
  required: boolean;
  group_name: string;
  position: string;
  searchable: boolean;
  is_personal: boolean;
  sensitivity: Sensitivity;
  purpose: string;
  legal_basis: LegalBasis | "";
  retention_rule: string;
  max_length: string;
  pattern: string;
  pattern_hint: string;
  min: string;
  max: string;
  decimals: string;
  options: OptionRow[];
};

const EMPTY: FormState = {
  entity: "party",
  key: "",
  keyTouched: false,
  label: "",
  help_text: "",
  field_type: "text",
  required: false,
  group_name: "",
  position: "0",
  searchable: false,
  is_personal: false,
  sensitivity: "normal",
  purpose: "",
  legal_basis: "",
  retention_rule: "",
  max_length: "",
  pattern: "",
  pattern_hint: "",
  min: "",
  max: "",
  decimals: "",
  options: [],
};

/** Technischen Schlüssel aus der Bezeichnung vorschlagen: „Größe (cm)“ → groesse_cm */
function slug(label: string, letterFirst = true): string {
  let s = label
    .toLowerCase()
    .replace(/ä/g, "ae")
    .replace(/ö/g, "oe")
    .replace(/ü/g, "ue")
    .replace(/ß/g, "ss")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (letterFirst && s && !/^[a-z]/.test(s)) s = `f_${s}`;
  return s.slice(0, 50);
}

const str = (v: unknown) => (v === null || v === undefined ? "" : String(v).replace(".", ","));

function fromDefinition(d: FieldDefinition): FormState {
  return {
    entity: d.entity,
    key: d.key,
    keyTouched: true,
    label: d.label,
    help_text: d.help_text ?? "",
    field_type: d.field_type,
    required: d.required,
    group_name: d.group_name ?? "",
    position: String(d.position),
    searchable: d.searchable,
    is_personal: d.is_personal,
    sensitivity: d.sensitivity,
    purpose: d.purpose ?? "",
    legal_basis: d.legal_basis ?? "",
    retention_rule: d.retention_rule ?? "",
    max_length: d.config.max_length ? String(d.config.max_length) : "",
    pattern: d.config.pattern ?? "",
    pattern_hint: d.config.pattern_hint ?? "",
    min: str(d.config.min),
    max: str(d.config.max),
    decimals: d.config.decimals !== undefined ? String(d.config.decimals) : "",
    options: (d.config.options ?? []).map((o) => ({ ...o, saved: true, keyTouched: true })),
  };
}

/** Zahl aus einem Eingabefeld; ungültige Eingaben gehen unverändert an die API (die meldet den Fehler). */
function num(v: string): number | string | undefined {
  const t = v.trim().replace(",", ".");
  if (!t) return undefined;
  return Number.isFinite(Number(t)) ? Number(t) : t;
}

function buildConfig(f: FormState): FieldConfig {
  const t = f.field_type;
  const c: FieldConfig = {};
  if (TEXT_TYPES.includes(t) && f.max_length.trim()) c.max_length = num(f.max_length) as number;
  if (t === "text") {
    if (f.pattern.trim()) c.pattern = f.pattern.trim();
    if (f.pattern_hint.trim()) c.pattern_hint = f.pattern_hint.trim();
  }
  if (NUMBER_TYPES.includes(t)) {
    // Grenzen als Text, damit Dezimalwerte exakt bleiben
    if (f.min.trim()) c.min = f.min.trim().replace(",", ".");
    if (f.max.trim()) c.max = f.max.trim().replace(",", ".");
    if (t !== "integer" && f.decimals.trim()) c.decimals = num(f.decimals) as number;
  }
  if (OPTION_TYPES.includes(t)) {
    c.options = f.options.map(({ key, label, archived }) => ({
      key: key.trim(),
      label: label.trim(),
      ...(archived ? { archived: true } : {}),
    }));
  }
  return c;
}

export function FieldForm() {
  const { id } = useParams();
  const editing = !!id;
  const [params] = useSearchParams();
  const definition = useFieldDefinition(id);

  if (editing && definition.isLoading) return <p className="text-muted">Lädt …</p>;
  if (editing && definition.isError) return <ErrorBox message={definition.error.message} />;
  // Formular erst mit geladenen Daten; key: anderes Feld = neues Formular
  return (
    <FieldEditor
      key={id ?? "neu"}
      existing={editing ? definition.data : undefined}
      entity={params.get("objekt") ?? "party"}
    />
  );
}

function FieldEditor({ existing, entity }: { existing: FieldDefinition | undefined; entity: string }) {
  const editing = existing !== undefined;
  const navigate = useNavigate();
  const entities = useFieldEntities();
  const create = useCreateField();
  const update = useUpdateField(existing?.id ?? "");

  const [f, setF] = useState<FormState>(() => (existing ? fromDefinition(existing) : { ...EMPTY, entity }));
  const [defaultEdits, setDefaultEdits] = useState<CustomEdits>({});

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setF((s) => ({ ...s, [key]: value }));
  const text = (key: keyof FormState) => ({
    value: f[key] as string,
    onChange: (e: { target: { value: string } }) => set(key, e.target.value as never),
  });

  const mutation = editing ? update : create;
  const err = mutation.error instanceof ApiError ? mutation.error : null;
  const fe = (key: string) => err?.fields[key];

  const t = f.field_type;
  const config = buildConfig(f);
  // Vorschau-Definition für die Eingabe des Standardwerts
  const preview: FieldDefinition = {
    ...(existing ?? ({} as FieldDefinition)),
    id: "default",
    key: "default",
    label: "Standardwert",
    help_text: null,
    field_type: t,
    required: false,
    default_value: null,
    config,
  };
  const defaultBase = { default: existing?.default_value };

  function payload(): FieldDefinitionInput {
    const personal = f.is_personal;
    return {
      entity: f.entity,
      key: f.key.trim(),
      field_type: t,
      label: f.label.trim(),
      help_text: orNull(f.help_text),
      required: f.required,
      default_value: customPayload([preview], defaultEdits, defaultBase, true).default ?? null,
      config,
      group_name: orNull(f.group_name),
      position: Number(f.position) || 0,
      searchable: SEARCHABLE_TYPES.includes(t) && f.searchable,
      is_personal: personal,
      sensitivity: personal ? f.sensitivity : "normal",
      special_category: false,
      purpose: personal ? orNull(f.purpose) : null,
      legal_basis: personal && f.legal_basis ? f.legal_basis : null,
      retention_rule: personal ? orNull(f.retention_rule) : null,
    };
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      if (editing) {
        const { entity: _e, key: _k, field_type: _t, ...changes } = payload();
        await update.mutateAsync(changes);
      } else {
        await create.mutateAsync(payload());
      }
      navigate(`/system/felder?objekt=${f.entity}`);
    } catch {
      // Fehler wird über mutation.error angezeigt
    }
  }

  function setOption(i: number, patch: Partial<OptionRow>) {
    setF((s) => ({
      ...s,
      options: s.options.map((o, j) => {
        if (j !== i) return o;
        const next = { ...o, ...patch };
        if (patch.label !== undefined && !o.keyTouched) next.key = slug(patch.label, false);
        return next;
      }),
    }));
  }

  const entityLabel = entities.data?.find((e) => e.key === f.entity)?.label ?? f.entity;
  const archived = !!existing?.archived_at;

  return (
    <form onSubmit={submit} className="flex max-w-[1100px] flex-col gap-4" noValidate>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-[12.5px] text-muted">
            <Link to={`/system/felder?objekt=${f.entity}`} className="text-muted no-underline hover:text-text">
              Eigene Felder
            </Link>{" "}
            / {entityLabel}
          </div>
          <h1 className="mt-1 mb-0 text-xl font-semibold tracking-tight">
            {editing ? `${existing?.label} bearbeiten` : "Neues Feld"}
            {archived && <span className="ml-3 border border-line px-2 py-0.5 align-middle text-[11px] font-semibold text-muted">Archiviert</span>}
          </h1>
        </div>
        <div className="flex flex-wrap gap-2">
          {editing && (
            <Button variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ archived: !archived })}>
              {archived ? <ArchiveRestore size={15} aria-hidden="true" /> : <Archive size={15} aria-hidden="true" />}
              {archived ? "Wiederherstellen" : "Archivieren"}
            </Button>
          )}
          <Button variant="ghost" onClick={() => navigate(`/system/felder?objekt=${f.entity}`)}>
            Abbrechen
          </Button>
          <Button variant="primary" type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Speichert …" : "Speichern"}
          </Button>
        </div>
      </div>

      <ErrorBox message={err?.message ?? (mutation.error ? String(mutation.error.message) : null)} />
      {archived && (
        <p className="m-0 text-muted">
          Archivierte Felder erscheinen nicht mehr in Formularen und Akten. Gespeicherte Werte bleiben erhalten.
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <CardTitle title="Grunddaten" />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Objekt" error={fe("entity")}>
                {(fid) => (
                  <Select id={fid} {...text("entity")} disabled={editing}>
                    {(entities.data ?? [{ key: f.entity, label: entityLabel }]).map((e) => (
                      <option key={e.key} value={e.key}>
                        {e.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Feldtyp" error={fe("field_type")} hint={editing ? "Nach dem Anlegen nicht änderbar" : undefined}>
                {(fid) => (
                  <Select
                    id={fid}
                    value={t}
                    disabled={editing}
                    onChange={(e) => {
                      set("field_type", e.target.value as FieldType);
                      setDefaultEdits({});
                    }}
                  >
                    {(Object.keys(FIELD_TYPE_LABEL) as FieldType[]).map((k) => (
                      <option key={k} value={k}>
                        {FIELD_TYPE_LABEL[k]}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Bezeichnung *" error={fe("label")}>
                {(fid) => (
                  <Input
                    id={fid}
                    value={f.label}
                    autoFocus={!editing}
                    onChange={(e) => {
                      const label = e.target.value;
                      setF((s) => ({ ...s, label, key: s.keyTouched ? s.key : slug(label) }));
                    }}
                  />
                )}
              </Field>
              <Field
                label="Technischer Schlüssel *"
                error={fe("key")}
                hint={editing ? "Nach dem Anlegen nicht änderbar" : "Kleinbuchstaben, Ziffern, _ · für API und Vorlagen"}
              >
                {(fid) => (
                  <Input
                    id={fid}
                    value={f.key}
                    disabled={editing}
                    className="font-mono"
                    onChange={(e) => setF((s) => ({ ...s, key: e.target.value, keyTouched: true }))}
                  />
                )}
              </Field>
              <Field label="Hilfetext" className="sm:col-span-2" hint="Erscheint unter dem Eingabefeld">
                {(fid) => <Input id={fid} {...text("help_text")} />}
              </Field>
            </div>
          </Card>

          {(TEXT_TYPES.includes(t) || NUMBER_TYPES.includes(t)) && (
            <Card className="flex flex-col gap-4">
              <CardTitle title="Prüfregeln" />
              {TEXT_TYPES.includes(t) && (
                <div className="grid gap-3 sm:grid-cols-[160px_minmax(0,1fr)]">
                  <Field label="Höchstlänge" error={fe("config.max_length")} hint={t === "text" ? "Standard 255" : "Standard 5000"}>
                    {(fid) => <Input id={fid} inputMode="numeric" {...text("max_length")} />}
                  </Field>
                  {t === "text" && (
                    <Field label="Muster (regulärer Ausdruck)" error={fe("config.pattern")} hint="z. B. [A-ZÄÖÜ]{1,3}-[A-Z]{1,2} \d{1,4}">
                      {(fid) => <Input id={fid} className="font-mono" {...text("pattern")} />}
                    </Field>
                  )}
                  {t === "text" && (
                    <Field label="Hinweis bei falschem Muster" className="sm:col-span-2" error={fe("config.pattern_hint")} hint="z. B. „Kennzeichen wie HH-AB 123“">
                      {(fid) => <Input id={fid} {...text("pattern_hint")} />}
                    </Field>
                  )}
                </div>
              )}
              {NUMBER_TYPES.includes(t) && (
                <div className="grid gap-3 sm:grid-cols-3">
                  <Field label="Minimum" error={fe("config.min")}>
                    {(fid) => <Input id={fid} inputMode="decimal" {...text("min")} />}
                  </Field>
                  <Field label="Maximum" error={fe("config.max")}>
                    {(fid) => <Input id={fid} inputMode="decimal" {...text("max")} />}
                  </Field>
                  {t !== "integer" && (
                    <Field label="Nachkommastellen" error={fe("config.decimals")} hint="0 bis 6, Standard 2">
                      {(fid) => <Input id={fid} inputMode="numeric" {...text("decimals")} />}
                    </Field>
                  )}
                </div>
              )}
            </Card>
          )}

          {OPTION_TYPES.includes(t) && (
            <Card className="flex flex-col gap-3">
              <div className="flex items-center justify-between">
                <CardTitle title="Optionen" sub="Gespeicherte Optionen lassen sich umbenennen und archivieren, aber nicht löschen" />
                <Button
                  variant="ghost"
                  onClick={() => set("options", [...f.options, { key: "", label: "", saved: false, keyTouched: false }])}
                >
                  <Plus size={15} aria-hidden="true" /> Option
                </Button>
              </div>
              {fe("config.options") && <span className="text-[12px] text-warn-text">{fe("config.options")}</span>}
              {f.options.length === 0 && <p className="m-0 text-muted">Noch keine Optionen.</p>}
              {f.options.map((o, i) => (
                <div key={i} className="grid items-start gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto_auto]">
                  <Field label={`Bezeichnung ${i + 1}`} error={fe(`config.options.${i}.label`)}>
                    {(fid) => <Input id={fid} value={o.label} onChange={(e) => setOption(i, { label: e.target.value })} />}
                  </Field>
                  <Field label="Schlüssel" error={fe(`config.options.${i}.key`)}>
                    {(fid) => (
                      <Input
                        id={fid}
                        className="font-mono"
                        value={o.key}
                        disabled={o.saved}
                        onChange={(e) => setOption(i, { key: e.target.value, keyTouched: true })}
                      />
                    )}
                  </Field>
                  <FieldAction>
                    <Checkbox label="Archiviert" checked={!!o.archived} onChange={(e) => setOption(i, { archived: e.target.checked })} />
                  </FieldAction>
                  <FieldAction>
                    {!o.saved && (
                      <button
                        type="button"
                        aria-label={`Option ${i + 1} entfernen`}
                        title="Entfernen"
                        onClick={() => set("options", f.options.filter((_, j) => j !== i))}
                        className="border border-transparent p-1.5 text-faint hover:border-line hover:text-text"
                      >
                        <Trash2 size={15} />
                      </button>
                    )}
                  </FieldAction>
                </div>
              ))}
            </Card>
          )}

          <Card className="flex flex-col gap-4">
            <CardTitle title="Darstellung und Verhalten" />
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_120px]">
              <Field label="Gruppe" hint={`Karte in Formular und Akte, leer = „${DEFAULT_GROUP}“`} error={fe("group_name")}>
                {(fid) => <Input id={fid} {...text("group_name")} />}
              </Field>
              <Field label="Reihenfolge" hint="Kleinere zuerst" error={fe("position")}>
                {(fid) => <Input id={fid} type="number" {...text("position")} />}
              </Field>
            </div>
            <CustomFieldInput
              definition={preview}
              value={inputValue(preview, defaultEdits, defaultBase, true)}
              onChange={(v) => setDefaultEdits({ default: v })}
              error={fe("default_value")}
            />
            <div className="flex flex-wrap gap-5">
              <Checkbox label="Pflichtfeld" checked={f.required} onChange={(e) => set("required", e.target.checked)} />
              {SEARCHABLE_TYPES.includes(t) && (
                <Checkbox label="In der Suche berücksichtigen" checked={f.searchable} onChange={(e) => set("searchable", e.target.checked)} />
              )}
            </div>
            {fe("searchable") && <span className="text-[12px] text-warn-text">{fe("searchable")}</span>}
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <CardTitle title="Datenschutz" sub="Personenbezogene Felder brauchen Zweck, Rechtsgrundlage und Löschregel" />
            <Checkbox
              label="Enthält personenbezogene Daten"
              checked={f.is_personal}
              onChange={(e) => set("is_personal", e.target.checked)}
            />
            {f.is_personal && (
              <>
                <Field label="Einstufung" error={fe("sensitivity")}>
                  {(fid) => (
                    <Select id={fid} {...text("sensitivity")}>
                      {(Object.keys(SENSITIVITY_LABEL) as Sensitivity[]).map((k) => (
                        <option key={k} value={k}>
                          {SENSITIVITY_LABEL[k]}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Zweck *" error={fe("purpose")} hint="Wofür wird der Wert verarbeitet?">
                  {(fid) => <Textarea id={fid} {...text("purpose")} />}
                </Field>
                <Field label="Rechtsgrundlage *" error={fe("legal_basis")}>
                  {(fid) => (
                    <Select id={fid} {...text("legal_basis")}>
                      <option value="">–</option>
                      {(Object.keys(LEGAL_BASIS_LABEL) as LegalBasis[]).map((k) => (
                        <option key={k} value={k}>
                          {LEGAL_BASIS_LABEL[k]}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field
                  label="Löschregel *"
                  error={fe("retention_rule")}
                  hint="Vorerst Freitext, z. B. „Mit dem Kunden löschen“. Wird mit dem Löschkonzept zur Frist."
                >
                  {(fid) => <Textarea id={fid} {...text("retention_rule")} />}
                </Field>
              </>
            )}
            <p className="m-0 text-[12.5px] text-muted">
              Felder für besondere Kategorien nach Art. 9 DSGVO (z. B. Gesundheitsdaten) sind gesperrt.
            </p>
            {fe("special_category") && <span className="text-[12px] text-warn-text">{fe("special_category")}</span>}
          </Card>
        </div>
      </div>
    </form>
  );
}
