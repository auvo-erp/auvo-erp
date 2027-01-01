// Datenzugriff für die EÜR (/api/buchhaltung/eur).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Period = { year: number; date_from?: string; date_to?: string };

export type Line = {
  number: number;
  label: string;
  section: string;
  abz: string;
  nabz: string;
  manual: boolean;
  twocol: boolean;
  total: boolean;
  codes: string[];
};
export type Check = { id: string; ok: boolean; level: "error" | "warning"; title: string; items: string[] };
export type Closing = {
  id: string;
  year: number;
  form_year: number;
  profit: string;
  preliminary: boolean;
  note: string | null;
  closed_at: string;
};
export type Report = {
  year: number;
  date_from: string;
  date_to: string;
  full_year: boolean;
  form_year: number;
  form_source: string;
  small_business: boolean;
  preliminary: boolean;
  profit: string;
  sections: Record<string, string>;
  lines: Line[];
  checks: Check[];
  closing: Closing | null;
  deviations: string[];
};
export type Flow = {
  code: string;
  code_label: string;
  amount: string;
  source: string;
  source_label: string;
  date: string | null;
  ref: string;
  text: string | null;
  link: string | null;
  account: string | null;
  note: string | null;
};
export type Code = { code: string; label: string; line: number; line_label: string; manual_only: boolean };
export type ManualValue = {
  id: string;
  year: number;
  code: string;
  code_label: string;
  line: number | null;
  amount: string;
  note: string | null;
  updated_at: string;
};

const KEY = ["buchhaltung", "eur"];
const BASE = "/api/buchhaltung/eur";

/** Abfrage für Jahr und Zeitraum; leere Daten fallen weg. */
export function periodQuery(p: Period, extra: Record<string, string | number | undefined> = {}): string {
  return query({ year: p.year, date_from: p.date_from || undefined, date_to: p.date_to || undefined, ...extra });
}

export function reportUrl(p: Period, kind: "pdf" | "lines" | "flows"): string {
  return kind === "pdf" ? `${BASE}/report.pdf${periodQuery(p)}` : `${BASE}/report.csv${periodQuery(p, { kind })}`;
}

export function reportFilename(p: Period, kind: "pdf" | "lines" | "flows"): string {
  const part = p.date_from || p.date_to ? `-${p.date_from || `${p.year}-01-01`}-bis-${p.date_to || `${p.year}-12-31`}` : "";
  return kind === "pdf" ? `EUeR-${p.year}${part}.pdf` : `EUeR-${p.year}${part}-${kind === "lines" ? "zeilen" : "einzelposten"}.csv`;
}

export function useYears() {
  return useQuery({ queryKey: [...KEY, "years"], queryFn: () => http.get<{ years: number[]; current: number }>(`${BASE}/years`) });
}

export function useReport(p: Period) {
  return useQuery({
    queryKey: [...KEY, "report", p],
    queryFn: () => http.get<Report>(`${BASE}/report${periodQuery(p)}`),
    placeholderData: (prev) => prev,
  });
}

export function useFlows(p: Period, line: number | null) {
  return useQuery({
    queryKey: [...KEY, "flows", p, line],
    queryFn: () => http.get<Flow[]>(`${BASE}/flows${periodQuery(p, { line: line ?? undefined })}`),
    enabled: line !== null,
  });
}

export function useCodes(year: number) {
  return useQuery({ queryKey: [...KEY, "codes", year], queryFn: () => http.get<Code[]>(`${BASE}/codes${query({ year })}`), staleTime: Infinity });
}

export function useManualValues(year: number) {
  return useQuery({ queryKey: [...KEY, "manual", year], queryFn: () => http.get<ManualValue[]>(`${BASE}/manual${query({ year })}`) });
}

export function useClosings(year: number) {
  return useQuery({ queryKey: [...KEY, "closings", year], queryFn: () => http.get<Closing[]>(`${BASE}/closings${query({ year })}`) });
}

function useChange<A>(fn: (a: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export type ManualInput = { code: string; amount: string; note: string | null };

export function useCreateManual() {
  return useChange((body: ManualInput & { year: number }) => http.post<ManualValue>(`${BASE}/manual`, body));
}

export function useUpdateManual() {
  return useChange(({ id, ...body }: ManualInput & { id: string }) => http.patch<ManualValue>(`${BASE}/manual/${id}`, body));
}

export function useDeleteManual() {
  return useChange((id: string) => http.del(`${BASE}/manual/${id}`));
}

export function useClose() {
  return useChange((body: { year: number; note: string | null; confirm_preliminary: boolean }) => http.post<Closing>(`${BASE}/closings`, body));
}

export const closingPdfUrl = (id: string) => `${BASE}/closings/${id}/pdf`;

// ---------- Dashboard (seit 0.2) ----------

export type DashboardProfit = {
  year: number;
  date_from: string;
  date_to: string;
  profit: string;
  income: string;
  expenses: string;
  preliminary: boolean;
  open_checks: number;
  /** `null`: im Vorjahreszeitraum keine Zahlungen */
  previous_profit: string | null;
  months: { month: string; profit: string }[];
};

export function useDashboardProfit() {
  return useQuery({ queryKey: [...KEY, "dashboard"], queryFn: () => http.get<DashboardProfit>(`${BASE}/dashboard`) });
}

/** Veränderung zum Vorjahr in Prozent, nur bei Gewinn im Vorjahr sinnvoll (sonst `null`). */
export function changePercent(current: string, previous: string | null): number | null {
  const prev = Number(previous);
  if (previous == null || !(prev > 0)) return null;
  return Math.round(((Number(current) - prev) / prev) * 100);
}
