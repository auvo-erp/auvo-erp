import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ME_KEY } from "./auth";
import { http } from "./http";

export { ApiError } from "./http";

export type Health = {
  status: string;
  version: string;
  database: string;
  /** Zugang zu den Beispieldaten (seit 0.103), sonst null */
  demo?: { email: string; password: string } | null;
};

export type ModuleStatus = "active" | "disabled" | "error";

export type ModuleInfo = {
  id: string;
  name: string | null;
  version: string | null;
  status: ModuleStatus;
  reason: string | null;
  depends: string[];
  /** Module, die dieses brauchen */
  dependents: string[];
  description: string;
  author: string;
  license: string;
  /** im eigenen Mandanten aktiv */
  active: boolean;
  /** hat Einstellungen (Formular unter /system/module/<id>) */
  settings: boolean;
  /** zusätzliche eigene Einstellungsseite des Moduls (Pfad ohne führenden Schrägstrich) */
  settings_page: string | null;
  /** hat Hintergrundaufgaben (Anzeige unter /system/module/<id>, seit 0.29) */
  jobs: boolean;
};

/** Hintergrundaufgabe eines Moduls mit dem letzten Lauf im eigenen Mandanten. */
export type ModuleJob = {
  key: string;
  label: string;
  every_seconds: number;
  started_at: string | null;
  finished_at: string | null;
  result: number | null;
  error: string | null;
  last_success_at: string | null;
  running: boolean;
};

export type SettingType = "text" | "textarea" | "integer" | "decimal" | "boolean" | "select" | "secret";

export type SettingField = {
  key: string;
  label: string;
  description: string;
  type: SettingType;
  nullable: boolean;
  default: unknown;
  options: { value: string; label: string }[];
};

export type ModuleSettings = {
  module: string;
  name: string;
  page: string | null;
  fields: SettingField[];
  values: Record<string, unknown>;
  /** gesetzte Geheimnisse (Werte kommen nie zurück) */
  secrets_set: string[];
};

export type ModuleChange = { applied: boolean; also: { id: string; name: string }[] };

export type MenuEntry = {
  label: string;
  path: string;
  module: string;
  icon: string;
  order: number;
  /** Bereich der Sidebar (verkauf, einkauf, lager, finanzen, weitere, system) */
  group: string;
  group_label: string;
  group_order: number;
  /** Pfad des Hauptpunkts, unter dem der Eintrag als Unterpunkt steht (seit 0.39) */
  parent?: string | null;
};

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => http.get<Health>("/api/health"),
    refetchInterval: 30_000,
  });
}

export function useModules(enabled = true) {
  return useQuery({
    queryKey: ["modules"],
    queryFn: () => http.get<ModuleInfo[]>("/api/modules"),
    enabled,
  });
}

/**
 * Modul im eigenen Mandanten ein- oder ausschalten. Ohne `confirm` ändert der Server nichts,
 * wenn weitere Module mitbetroffen wären (`applied: false`, Liste in `also`).
 */
export function useModuleChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, active, confirm }: { id: string; active: boolean; confirm: boolean }) =>
      http.post<ModuleChange>(`/api/modules/${id}/${active ? "activate" : "deactivate"}`, { confirm }),
    onSuccess: (result) => {
      if (!result.applied) return;
      void qc.invalidateQueries({ queryKey: ["modules"] });
      void qc.invalidateQueries({ queryKey: ["menu"] });
      void qc.invalidateQueries({ queryKey: ME_KEY });
    },
  });
}

export function useModuleSettings(id: string, enabled = true) {
  return useQuery({
    queryKey: ["modules", id, "settings"],
    queryFn: () => http.get<ModuleSettings>(`/api/modules/${id}/settings`),
    enabled,
  });
}

export function useModuleJobs(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["modules", id, "jobs"],
    queryFn: () => http.get<ModuleJob[]>(`/api/modules/${id}/jobs`),
    enabled,
    refetchInterval: 30_000,
  });
}

/** Nur geänderte Einstellungen senden; null oder "" = Standard bzw. Geheimnis entfernen. */
export function useSaveModuleSettings(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      http.put<ModuleSettings>(`/api/modules/${id}/settings`, { values }),
    onSuccess: (data) => qc.setQueryData(["modules", id, "settings"], data),
  });
}

export function useMenu() {
  return useQuery({
    queryKey: ["menu"],
    queryFn: () => http.get<MenuEntry[]>("/api/menu"),
  });
}

/**
 * Zahlen neben den Menüeinträgen (seit 0.68), Pfad → Anzahl. Module laden sie nach einer
 * Änderung mit `invalidateQueries({ queryKey: ["menuCounts"] })` neu.
 */
export function useMenuCounts(): Record<string, number> {
  return (
    useQuery({
      queryKey: ["menuCounts"],
      queryFn: () => http.get<Record<string, number>>("/api/menu/counts"),
      refetchInterval: 5 * 60_000,
    }).data ?? {}
  );
}
