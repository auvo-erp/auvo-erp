// Datenzugriff für die Umsatzsteuer-Voranmeldung (/api/buchhaltung/ustva, seit 0.94).
import { type BadgeTone, http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Method = "ist" | "soll";
export type Interval = "month" | "quarter" | "none";
export type Config = {
  method: Method;
  interval: Interval;
  extension: boolean;
  special_prepayment: string | null;
};
export type State = "running" | "open" | "overdue" | "filed" | "changed" | "none";
export type Period = {
  /** wie in ELSTER: 1 bis 12 = Monat, 41 bis 44 = Quartal */
  number: number;
  label: string;
  due: string;
  payment: string;
  state: State;
  preliminary: boolean;
  filed_on: string | null;
};
export type Overview = {
  year: number;
  small_business: boolean;
  config: (Config & { inherited: boolean }) | null;
  suggested_prepayment: string | null;
  periods: Period[];
};
export type Line = {
  number: number;
  label: string;
  section: string;
  base_kz: string | null;
  base: string | null;
  tax_kz: string | null;
  tax: string | null;
  computed: boolean;
  total: boolean;
};
export type Check = { id: string; level: "error" | "warning"; title: string; items: string[] };
export type Entry = { id: string; line: number; base: string | null; tax: string | null; note: string };
export type Filing = {
  id: string;
  corrected: boolean;
  payment: string;
  preliminary: boolean;
  filed_on: string;
  note: string | null;
};
export type Detail = {
  period: Period;
  form_source: string;
  sections: Record<string, string>;
  lines: Line[];
  checks: Check[];
  entries: Entry[];
  filings: Filing[];
  deviations: string[];
};
export type LineItem = {
  day: string;
  net: string;
  vat: string;
  source_label: string;
  ref: string;
  text: string | null;
  link: string | null;
};
export type Due = { configured: boolean; small_business: boolean; periods: Period[]; year_of: Record<string, number>; ec: (EcPeriod & { year: number })[] };

/** Zusammenfassende Meldung (seit 0.98): Beträge in vollen Euro */
export type EcPeriod = { number: number; label: string; due: string; state: State; total: number; filed_on: string | null };
export type EcRow = {
  vat_id: string;
  /** wie im Formular: L = Lieferung, S = sonstige Leistung */
  kind: "L" | "S";
  amount: number;
  party_name: string;
  items: { day: string; net: string; ref: string; invoice_id: string }[];
};
export type EcDetail = {
  period: EcPeriod;
  rows: EcRow[];
  checks: Check[];
  filings: { id: string; corrected: boolean; filed_on: string; note: string | null }[];
  deviations: string[];
};

export const STATE: Record<State, { label: string; tone: BadgeTone }> = {
  running: { label: "läuft noch", tone: "neutral" },
  open: { label: "abzugeben", tone: "info" },
  overdue: { label: "überfällig", tone: "warn" },
  filed: { label: "abgegeben", tone: "good" },
  changed: { label: "berichtigen", tone: "warn" },
  none: { label: "nicht nötig", tone: "neutral" },
};

// unter dem Schlüssel des Moduls: Änderungen laden auch den Jahresabschluss neu
const KEY = ["buchhaltung"];
const BASE = "/api/buchhaltung/ustva";

export function useOverview(year: number) {
  return useQuery({ queryKey: [...KEY, "ustva", year], queryFn: () => http.get<Overview>(`${BASE}/years/${year}`) });
}

export function useDetail(year: number, period: number) {
  return useQuery({
    queryKey: [...KEY, "ustva", year, period],
    queryFn: () => http.get<Detail>(`${BASE}/periods/${year}/${period}`),
  });
}

export function useItems(year: number, period: number, line: number) {
  return useQuery({
    queryKey: [...KEY, "ustva", year, period, "items", line],
    queryFn: () => http.get<LineItem[]>(`${BASE}/periods/${year}/${period}/items${query({ line })}`),
  });
}

export function useDue() {
  return useQuery({ queryKey: [...KEY, "ustva", "due"], queryFn: () => http.get<Due>(`${BASE}/due`) });
}

function useChange<A>(fn: (a: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export const useSaveConfig = (year: number) => useChange((body: Config) => http.put(`${BASE}/years/${year}`, body));

export type EntryInput = { year: number; period: number; line: number; base: string | null; tax: string | null; note: string };
export const useCreateEntry = () => useChange((body: EntryInput) => http.post(`${BASE}/entries`, body));
export const useDeleteEntry = () => useChange((id: string) => http.del(`${BASE}/entries/${id}`));

export type FilingInput = { year: number; period: number; filed_on: string; note: string | null; confirm_preliminary: boolean };
export const useFile = () => useChange((body: FilingInput) => http.post(`${BASE}/filings`, body));

export function useEcYear(year: number) {
  return useQuery({ queryKey: [...KEY, "zm", year], queryFn: () => http.get<EcPeriod[]>(`${BASE}/ec/years/${year}`) });
}

export function useEcDetail(year: number, period: number) {
  return useQuery({
    queryKey: [...KEY, "zm", year, period],
    queryFn: () => http.get<EcDetail>(`${BASE}/ec/periods/${year}/${period}`),
  });
}

export type EcFilingInput = { year: number; period: number; filed_on: string; note: string | null };
export const useFileEc = () => useChange((body: EcFilingInput) => http.post(`${BASE}/ec/filings`, body));

export const filingPdfUrl = (id: string) => `${BASE}/filings/${id}/pdf`;

/** Betrag zum Einfügen in ELSTER: Komma, ohne Tausenderpunkt und Währung. */
export const plain = (value: string) => value.replace(".", ",");

/** Zeile mit Wert; die verbleibende Vorauszahlung ist in jedem Fall auszufüllen. */
export const filled = (l: Line) => Number(l.base ?? 0) !== 0 || Number(l.tax ?? 0) !== 0 || l.tax_kz === "83";

/** Heute als JJJJ-MM-TT in Ortszeit. */
export const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
