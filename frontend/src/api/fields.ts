import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, query } from "./http";

export type FieldType =
  | "text"
  | "textarea"
  | "integer"
  | "decimal"
  | "currency"
  | "percent"
  | "date"
  | "datetime"
  | "boolean"
  | "select"
  | "multiselect"
  | "email"
  | "phone"
  | "url";
export type Sensitivity = "normal" | "sensitive";
export type LegalBasis =
  | "consent"
  | "contract"
  | "legal_obligation"
  | "vital_interests"
  | "public_task"
  | "legitimate_interests";

export const FIELD_TYPE_LABEL: Record<FieldType, string> = {
  text: "Text (einzeilig)",
  textarea: "Text (mehrzeilig)",
  integer: "Ganze Zahl",
  decimal: "Dezimalzahl",
  currency: "Währung (EUR)",
  percent: "Prozent",
  date: "Datum",
  datetime: "Datum mit Uhrzeit",
  boolean: "Ja/Nein",
  select: "Auswahl",
  multiselect: "Mehrfachauswahl",
  email: "E-Mail",
  phone: "Telefon",
  url: "Internetadresse",
};

export const LEGAL_BASIS_LABEL: Record<LegalBasis, string> = {
  consent: "Einwilligung (Art. 6 Abs. 1 lit. a)",
  contract: "Vertrag (lit. b)",
  legal_obligation: "Rechtliche Pflicht (lit. c)",
  vital_interests: "Lebenswichtige Interessen (lit. d)",
  public_task: "Öffentliche Aufgabe (lit. e)",
  legitimate_interests: "Berechtigtes Interesse (lit. f)",
};

export const SENSITIVITY_LABEL: Record<Sensitivity, string> = {
  normal: "Normal",
  sensitive: "Sensibel",
};

export type FieldOption = { key: string; label: string; archived?: boolean };

export type FieldConfig = {
  max_length?: number;
  pattern?: string;
  pattern_hint?: string;
  min?: string | number;
  max?: string | number;
  decimals?: number;
  options?: FieldOption[];
};

export type FieldDefinition = {
  id: string;
  entity: string;
  key: string;
  label: string;
  help_text: string | null;
  field_type: FieldType;
  required: boolean;
  default_value: unknown;
  config: FieldConfig;
  group_name: string | null;
  position: number;
  searchable: boolean;
  is_personal: boolean;
  sensitivity: Sensitivity;
  special_category: boolean;
  purpose: string | null;
  legal_basis: LegalBasis | null;
  retention_rule: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
};

export type FieldDefinitionInput = Omit<FieldDefinition, "id" | "archived_at" | "created_at" | "updated_at">;

export type Entity = { key: string; label: string };

/** Werte eigener Felder, wie sie in `custom` stehen. */
export type CustomValues = Record<string, unknown>;

export function useFieldEntities() {
  return useQuery({
    queryKey: ["field-entities"],
    queryFn: () => http.get<Entity[]>("/api/fields/entities"),
    staleTime: Infinity,
  });
}

export function useFieldDefinitions(entity: string, includeArchived = false) {
  return useQuery({
    queryKey: ["fields", entity, includeArchived],
    queryFn: () =>
      http.get<FieldDefinition[]>(`/api/fields${query({ entity, include_archived: includeArchived || undefined })}`),
  });
}

export function useFieldDefinition(id: string | undefined) {
  return useQuery({
    queryKey: ["field", id],
    queryFn: () => http.get<FieldDefinition>(`/api/fields/${id}`),
    enabled: !!id,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["fields"] });
    qc.invalidateQueries({ queryKey: ["field"] });
  };
}

export function useCreateField() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: FieldDefinitionInput) => http.post<FieldDefinition>("/api/fields", body),
    onSuccess: invalidate,
  });
}

export function useUpdateField(id: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: Partial<FieldDefinitionInput> & { archived?: boolean }) =>
      http.patch<FieldDefinition>(`/api/fields/${id}`, body),
    onSuccess: invalidate,
  });
}
