// Eigene Felder: Eingaben und Anzeige, erzeugt aus den Felddefinitionen der API.

import type { ReactNode } from "react";
import { useId } from "react";

import type { CustomValues, FieldDefinition } from "../api/fields";
import { Checkbox, Field, Input, Select, Textarea } from "./form";
import { Card, CardTitle } from "./ui";

/** Wert eines Eingabefelds: Text, Ja/Nein oder Liste (Mehrfachauswahl). */
export type InputValue = string | boolean | string[];
/** Vom Benutzer geänderte Felder, Schlüssel → Eingabewert. */
export type CustomEdits = Record<string, InputValue>;

export const DEFAULT_GROUP = "Weitere Angaben";

const pad = (n: number) => String(n).padStart(2, "0");

/** Gespeicherter Wert → Wert für das Eingabefeld. */
function toInput(d: FieldDefinition, v: unknown): InputValue {
  if (d.field_type === "boolean") return v === true;
  if (d.field_type === "multiselect") return Array.isArray(v) ? (v as string[]) : [];
  if (v === null || v === undefined) return "";
  if (d.field_type === "decimal" || d.field_type === "currency" || d.field_type === "percent") {
    return String(v).replace(".", ",");
  }
  if (d.field_type === "datetime") {
    const t = new Date(String(v));
    return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}T${pad(t.getHours())}:${pad(t.getMinutes())}`;
  }
  return String(v);
}

/** Eingabewert → Wert für die API (leer = null). */
function fromInput(v: InputValue): unknown {
  if (typeof v === "boolean") return v;
  if (Array.isArray(v)) return v.length ? v : null;
  const t = v.trim();
  return t ? t : null;
}

/** Aktueller Eingabewert: geändert, sonst gespeichert, beim Anlegen sonst Standardwert. */
export function inputValue(
  d: FieldDefinition,
  edits: CustomEdits,
  base: CustomValues | undefined,
  creating: boolean,
): InputValue {
  if (d.key in edits) return edits[d.key];
  return toInput(d, base?.[d.key] ?? (creating ? d.default_value : undefined));
}

/**
 * `custom` für die API. Beim Anlegen alle Felder, beim Bearbeiten nur die geänderten,
 * damit unveränderte Altwerte nicht neu geprüft werden.
 */
export function customPayload(
  definitions: FieldDefinition[] | undefined,
  edits: CustomEdits,
  base: CustomValues | undefined,
  creating: boolean,
): CustomValues {
  const out: CustomValues = {};
  for (const d of definitions ?? []) {
    if (!creating && !(d.key in edits)) continue;
    out[d.key] = fromInput(inputValue(d, edits, base, creating));
  }
  return out;
}

export function groupDefinitions(definitions: FieldDefinition[]): [string, FieldDefinition[]][] {
  const groups = new Map<string, FieldDefinition[]>();
  for (const d of definitions) {
    const g = d.group_name || DEFAULT_GROUP;
    groups.set(g, [...(groups.get(g) ?? []), d]);
  }
  return [...groups.entries()];
}

function visibleOptions(d: FieldDefinition, value: InputValue) {
  const selected = Array.isArray(value) ? value : [value];
  // Archivierte Optionen nur zeigen, wenn sie schon gewählt sind
  return (d.config.options ?? []).filter((o) => !o.archived || selected.includes(o.key));
}

function hintFor(d: FieldDefinition): string | undefined {
  const unit = d.field_type === "currency" ? "in Euro" : d.field_type === "percent" ? "in Prozent" : undefined;
  return [d.help_text, unit, d.config.pattern_hint].filter(Boolean).join(" · ") || undefined;
}

export function CustomFieldInput({
  definition: d,
  value,
  onChange,
  error,
  className = "",
}: {
  definition: FieldDefinition;
  value: InputValue;
  onChange: (v: InputValue) => void;
  error?: string;
  className?: string;
}) {
  const legendId = useId();
  const label = d.required ? `${d.label} *` : d.label;
  const hint = hintFor(d);
  const text = typeof value === "string" ? value : "";
  const note = error ? (
    <span className="text-[12px] text-warn-text">{error}</span>
  ) : (
    hint && <span className="text-[12px] text-faint">{hint}</span>
  );

  if (d.field_type === "boolean") {
    return (
      <div className={`flex flex-col justify-end gap-1.5 ${className}`}>
        <Checkbox
          label={label}
          checked={value === true}
          aria-invalid={!!error}
          onChange={(e) => onChange(e.target.checked)}
        />
        {note}
      </div>
    );
  }

  if (d.field_type === "multiselect") {
    const list = Array.isArray(value) ? value : [];
    return (
      <div role="group" aria-labelledby={legendId} className={`flex flex-col gap-1.5 ${className}`}>
        <span id={legendId} className="text-[12.5px] font-semibold text-muted">
          {label}
        </span>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {visibleOptions(d, list).map((o) => (
            <Checkbox
              key={o.key}
              label={o.label}
              checked={list.includes(o.key)}
              onChange={(e) =>
                onChange(e.target.checked ? [...list, o.key] : list.filter((k) => k !== o.key))
              }
            />
          ))}
        </div>
        {note}
      </div>
    );
  }

  return (
    <Field label={label} error={error} hint={hint} className={className}>
      {(id) => {
        const common = {
          id,
          value: text,
          "aria-invalid": !!error,
          onChange: (e: { target: { value: string } }) => onChange(e.target.value),
        };
        switch (d.field_type) {
          case "textarea":
            return <Textarea {...common} />;
          case "select":
            return (
              <Select {...common}>
                <option value="">–</option>
                {visibleOptions(d, text).map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </Select>
            );
          case "integer":
            return <Input {...common} inputMode="numeric" />;
          case "decimal":
          case "currency":
          case "percent":
            return <Input {...common} inputMode="decimal" />;
          case "date":
            return <Input {...common} type="date" />;
          case "datetime":
            return <Input {...common} type="datetime-local" />;
          case "email":
            return <Input {...common} type="email" />;
          case "phone":
            return <Input {...common} type="tel" />;
          case "url":
            return <Input {...common} type="url" placeholder="https://" />;
          default:
            return <Input {...common} maxLength={d.config.max_length} />;
        }
      }}
    </Field>
  );
}

type InputsProps = {
  definitions: FieldDefinition[];
  edits: CustomEdits;
  base: CustomValues | undefined;
  creating: boolean;
  onEdit: (key: string, value: InputValue) => void;
  /** Feldfehler der API, z. B. { "custom.kennzeichen": "Pflichtfeld" } */
  errors?: Record<string, string>;
  /** Pfad der Fehler, z. B. "custom" oder "contacts.0.custom" */
  errorPrefix?: string;
};

/** Eingaben ohne Karten, als zweispaltiges Raster (z. B. für Ansprechpartner). */
export function CustomFieldGrid({ definitions, edits, base, creating, onEdit, errors, errorPrefix = "custom" }: InputsProps) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {definitions.map((d) => (
        <CustomFieldInput
          key={d.id}
          definition={d}
          value={inputValue(d, edits, base, creating)}
          onChange={(v) => onEdit(d.key, v)}
          error={errors?.[`${errorPrefix}.${d.key}`]}
          className={d.field_type === "textarea" || d.field_type === "multiselect" ? "sm:col-span-2" : ""}
        />
      ))}
    </div>
  );
}

/** Eingaben als Karten, eine je Gruppe (Kundenformular). */
export function CustomFieldCards(props: InputsProps) {
  return (
    <>
      {groupDefinitions(props.definitions).map(([group, defs]) => (
        <Card key={group} className="flex flex-col gap-4">
          <CardTitle title={group} />
          <CustomFieldGrid {...props} definitions={defs} />
        </Card>
      ))}
    </>
  );
}

// ---------- Anzeige ----------

function numberFormat(d: FieldDefinition): Intl.NumberFormatOptions {
  const decimals = d.config.decimals ?? 2;
  if (d.field_type === "currency") return { style: "currency", currency: "EUR", minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  return { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
}

function optionLabel(d: FieldDefinition, key: string): string {
  return d.config.options?.find((o) => o.key === key)?.label ?? key;
}

/** Gespeicherten Wert lesbar darstellen; null, wenn leer. */
export function formatCustomValue(d: FieldDefinition, v: unknown): ReactNode {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) return null;
  const s = String(v);
  switch (d.field_type) {
    case "boolean":
      return v ? "Ja" : "Nein";
    case "integer":
      return Number(v).toLocaleString("de-DE");
    case "decimal":
    case "currency":
      return Number(v).toLocaleString("de-DE", numberFormat(d));
    case "percent":
      return `${Number(v).toLocaleString("de-DE", numberFormat(d))} %`;
    case "date":
      return new Date(`${s}T00:00:00`).toLocaleDateString("de-DE");
    case "datetime":
      return new Date(s).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
    case "select":
      return optionLabel(d, s);
    case "multiselect":
      return (v as string[]).map((k) => optionLabel(d, k)).join(", ");
    case "email":
      return <a href={`mailto:${s}`} className="text-blue">{s}</a>;
    case "phone":
      return <a href={`tel:${s}`} className="text-blue">{s}</a>;
    case "url":
      return (
        <a href={s} target="_blank" rel="noopener noreferrer" className="text-blue">
          {s}
        </a>
      );
    case "textarea":
      return <span className="whitespace-pre-line">{s}</span>;
    default:
      return s;
  }
}
