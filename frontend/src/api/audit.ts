import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { http } from "./http";

export type AuditCategory = "login" | "access" | "data";

export type AuditEntry = {
  id: string;
  occurred_at: string;
  category: AuditCategory;
  action: string;
  actor_id: string | null;
  actor_label: string | null;
  entity_type: string | null;
  entity_id: string | null;
  summary: string;
  changes: Record<string, unknown> | null;
  ip: string | null;
};

export type AuditFilter = {
  category?: AuditCategory;
  q?: string;
  entity_type?: string;
  entity_id?: string;
  limit?: number;
  offset?: number;
};

export const CATEGORY_LABEL: Record<AuditCategory, string> = {
  login: "Anmeldung",
  access: "Benutzer & Rechte",
  data: "Daten",
};

export function useAudit(filter: AuditFilter, enabled = true) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(filter)) if (v !== undefined && v !== "") params.set(k, String(v));
  return useQuery({
    queryKey: ["audit", filter],
    queryFn: () =>
      http.get<{ items: AuditEntry[]; total: number; limit: number; offset: number }>(`/api/audit?${params}`),
    placeholderData: keepPreviousData,
    enabled,
  });
}
