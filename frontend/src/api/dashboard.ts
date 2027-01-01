import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http } from "./http";

export type ConfigValue = string | number | boolean | null;

/** Ein Widget im Dashboard: Position und Größe im 12-Spalten-Raster, Einstellungen je Widget. */
export type WidgetItem = {
  /** eindeutig im Dashboard */
  id: string;
  /** "<modul>.<name>", z. B. "core.system" */
  widget: string;
  x: number;
  y: number;
  w: number;
  h: number;
  config: Record<string, ConfigValue>;
};

export type Dashboard = {
  items: WidgetItem[];
  /** user: eigenes, role: Vorlage der Rolle, default: Standardauswahl (items leer) */
  source: "user" | "role" | "default";
  role_name: string | null;
};

export type TemplateInfo = {
  role_id: string;
  role_name: string;
  has_template: boolean;
  /** Bereiche mit Vorlage, z. B. ["main", "verkauf"] (seit 0.40) */
  areas: string[];
};

/** Haupt-Dashboard (`main`) oder Bereich der Navigation, z. B. "verkauf" (seit 0.40). */
export type DashboardArea = string;

const ownKey = (area: DashboardArea) => ["dashboard", "own", area];
const tplKey = (roleId: string, area: DashboardArea) => ["dashboard", "templates", roleId, area];
const withArea = (path: string, area: DashboardArea) => (area === "main" ? path : `${path}?area=${encodeURIComponent(area)}`);

export function useDashboard(area: DashboardArea = "main") {
  return useQuery({ queryKey: ownKey(area), queryFn: () => http.get<Dashboard>(withArea("/api/dashboard", area)) });
}

export function useSaveDashboard(area: DashboardArea = "main") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (items: WidgetItem[]) => http.put<Dashboard>(withArea("/api/dashboard", area), { items }),
    onSuccess: (data) => qc.setQueryData(ownKey(area), data),
  });
}

/** Eigenes Layout löschen, danach gilt wieder die Vorlage. */
export function useResetDashboard(area: DashboardArea = "main") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => http.del<Dashboard>(withArea("/api/dashboard", area)),
    onSuccess: (data) => qc.setQueryData(ownKey(area), data),
  });
}

export function useDashboardTemplates() {
  return useQuery({
    queryKey: ["dashboard", "templates"],
    queryFn: () => http.get<TemplateInfo[]>("/api/dashboard/templates"),
  });
}

export function useDashboardTemplate(roleId: string, area: DashboardArea = "main") {
  return useQuery({
    queryKey: tplKey(roleId, area),
    queryFn: () => http.get<Dashboard>(withArea(`/api/dashboard/templates/${roleId}`, area)),
    enabled: !!roleId,
  });
}

export function useSaveDashboardTemplate(roleId: string, area: DashboardArea = "main") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (items: WidgetItem[]) => http.put<Dashboard>(withArea(`/api/dashboard/templates/${roleId}`, area), { items }),
    onSuccess: (data) => {
      qc.setQueryData(tplKey(roleId, area), data);
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useDeleteDashboardTemplate(roleId: string, area: DashboardArea = "main") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => http.del<void>(withArea(`/api/dashboard/templates/${roleId}`, area)),
    onSuccess: () => {
      // Vorlage weg: der Editor zeigt wieder die Standardauswahl
      qc.setQueryData<Dashboard>(tplKey(roleId, area), (d) => d && { ...d, items: [], source: "default" });
      void qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}
