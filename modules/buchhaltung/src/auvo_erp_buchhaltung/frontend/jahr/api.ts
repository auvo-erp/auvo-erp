// Datenzugriff und Rechenvorschau für den Jahresabschluss (/api/buchhaltung/jahr, seit 0.69).
import { fromInput, http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type State = "ok" | "open" | "hint";
export type Item = {
  id: string;
  title: string;
  state: State;
  details: string[];
  link: string | null;
  link_label: string | null;
  /** gesetzt: selbst abhaken */
  key: string | null;
  done: boolean;
};
export type Section = { key: string; title: string; items: Item[] };
export type Contract = { name: string; monthly: string; months: number; percent: number };
export type PhoneInput = { contracts: Contract[] };
export type Office = "none" | "yearly" | "costs" | "daily";
export type RoomsInput = {
  costs: { name: string; amount: string }[];
  total_area: string | null;
  workshop_area: string | null;
  workshop_months: number;
  office: Office;
  office_area: string | null;
  office_months: number;
  office_days: number | null;
};
export type Year = {
  year: number;
  ended: boolean;
  small_business: boolean;
  profit: string;
  open: number;
  ok: number;
  total: number;
  sections: Section[];
  deadline: string | null;
  closed_at: string | null;
  phone: PhoneInput | null;
  rooms: RoomsInput | null;
};

// unter dem Schlüssel des Moduls: Änderungen laden auch die EÜR neu
const KEY = ["buchhaltung"];
const BASE = "/api/buchhaltung/jahr";

export function useYear(year: number) {
  return useQuery({
    queryKey: [...KEY, "jahr", year],
    queryFn: () => http.get<Year>(`${BASE}/${year}`),
    placeholderData: (prev) => prev,
  });
}

function useChange<A>(fn: (a: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export function useSetDone(year: number) {
  return useChange(({ key, done }: { key: string; done: boolean }) => http.put(`${BASE}/${year}/punkte/${key}`, { done }));
}

/** Eingaben eines Rechners speichern; `null` entfernt sie samt Jahreswerten. */
export function useSaveHelper<T>(year: number, helper: "telefon" | "raeume") {
  return useChange((data: T | null) => (data ? http.put(`${BASE}/${year}/${helper}`, data) : http.del(`${BASE}/${year}/${helper}`)));
}

// ---------- Aufgabe für die Abgabe (Modul Aufgaben) ----------

const taskTitle = (year: number) => `Anlage EÜR ${year} an das Finanzamt übermitteln`;

export function useDeadlineTask(year: number, enabled: boolean) {
  return useQuery({
    queryKey: ["aufgaben", "abgabe", year],
    queryFn: () => http.get<{ total: number }>(`/api/aufgaben/tasks${query({ q: taskTitle(year), limit: 1 })}`),
    enabled,
  });
}

export function useCreateDeadlineTask() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ year, due }: { year: number; due: string }) =>
      http.post("/api/aufgaben/tasks", { title: taskTitle(year), due, important: true }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["aufgaben"] }),
  });
}

// ---------- Eingaben und Vorschau ----------

/** Zahl über 0 mit höchstens zwei Nachkommastellen, sonst null. */
export function positive(value: string): string | null {
  const t = value.replace(/m²|€|\s/gi, "");
  // "10.000" ohne Komma ist zehntausend
  const v = fromInput(/^\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, "") : t);
  return v && /^\d{1,6}(\.\d{1,2})?$/.test(v) && Number(v) > 0 ? v : null;
}

/** Ganze Zahl von 1 bis `max`, sonst null. */
export function whole(value: string, max: number): number | null {
  const v = value.replace("%", "").trim();
  return /^\d{1,3}$/.test(v) && Number(v) >= 1 && Number(v) <= max ? Number(v) : null;
}

const cent = (v: number) => Math.round((v + Number.EPSILON) * 100) / 100;

export function contractAmount(c: { monthly: string; months: string; percent: string }): number | null {
  const [monthly, months, percent] = [positive(c.monthly), whole(c.months, 12), whole(c.percent, 100)];
  return monthly && months && percent ? cent((Number(monthly) * months * percent) / 100) : null;
}

/** Anteil an den Kosten nach Fläche und Monaten. */
export function areaShare(costs: number, area: string, total: string, months: string): number | null {
  const [a, t, m] = [positive(area), positive(total), whole(months, 12)];
  return a && t && m && costs > 0 && Number(a) <= Number(t) ? cent((costs * Number(a) * m) / Number(t) / 12) : null;
}
