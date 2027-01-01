// Datenzugriff für Anlagenverzeichnis und Ausfüllhilfe (seit 0.64).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Group = "immateriell" | "kfz" | "buero" | "andere";
export type Method = "linear" | "degressive" | "full";
export type YearValue = {
  year: number;
  start: string;
  added: string;
  special: string;
  afa: string;
  disposed: string;
  end: string;
};
export type AssetInput = {
  name: string;
  group: Group;
  acquired_on: string;
  contributed: boolean;
  cost: string;
  method: Method;
  life_years: number | null;
  opening_year: number | null;
  opening_value: string | null;
  special: Record<string, string>;
  disposed_on: string | null;
  disposal: "sold" | "scrapped" | "withdrawn" | null;
  invoice_id: string | null;
  supplier: string | null;
  serial_number: string | null;
  note: string | null;
};
export type Asset = AssetInput & { id: string; value: YearValue | null; schedule: YearValue[] };
export type AveuerLine = { number: number | null; group: string; label: string; value: string };
export type Register = { year: number; form_year: number; small_business: boolean; assets: Asset[]; lines: AveuerLine[] };
export type Candidate = {
  invoice_id: string;
  invoice_ref: string;
  name: string;
  supplier: string | null;
  acquired_on: string;
  cost: string;
  group: Group;
};
export type HelpLine = {
  number: number | null;
  label: string;
  value: string | null;
  nabz: string | null;
  computed: boolean;
  hint: string | null;
};
export type Help = {
  year: number;
  form_year: number;
  form_source: string;
  small_business: boolean;
  preliminary: boolean;
  open_checks: string[];
  sections: { form: "EÜR" | "AVEÜR"; title: string; lines: HelpLine[] }[];
};

export const GROUPS: Record<Group, string> = {
  andere: "Maschinen, Geräte, Werkzeuge",
  buero: "Büroausstattung",
  kfz: "Kfz",
  immateriell: "Software, Lizenzen, Rechte",
};
export const METHODS: Record<Method, string> = {
  linear: "Linear (gleiche Beträge)",
  degressive: "Degressiv (anfangs mehr)",
  full: "Computer und Software: ganz im ersten Jahr",
};
export const DISPOSALS = { sold: "Verkauft", scrapped: "Entsorgt", withdrawn: "Privat entnommen" };

// unter dem Schlüssel des Moduls: Änderungen laden auch die EÜR neu
const KEY = ["buchhaltung"];
export const BASE = "/api/buchhaltung/anlagen";

export function useRegister(year: number) {
  return useQuery({
    queryKey: [...KEY, "anlagen", year],
    queryFn: () => http.get<Register>(`${BASE}${query({ year })}`),
    placeholderData: (prev) => prev,
  });
}

export function useCandidates() {
  return useQuery({ queryKey: [...KEY, "anlagen", "candidates"], queryFn: () => http.get<Candidate[]>(`${BASE}/candidates`) });
}

export function useHelp(year: number) {
  return useQuery({
    queryKey: [...KEY, "ausfuellhilfe", year],
    queryFn: () => http.get<Help>(`/api/buchhaltung/eur/ausfuellhilfe${query({ year })}`),
  });
}

function useChange<A>(fn: (a: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export function useSaveAsset(year: number) {
  return useChange(({ id, body }: { id?: string; body: AssetInput }) =>
    id ? http.put<Asset>(`${BASE}/${id}${query({ year })}`, body) : http.post<Asset>(`${BASE}${query({ year })}`, body),
  );
}

export function useDeleteAsset() {
  return useChange((id: string) => http.del(`${BASE}/${id}`));
}

/** Deutsche Eingabe („2.599,00“) als Dezimalzahl für die API. */
export const toDecimal = (v: string) => (v.includes(",") ? v.replace(/\./g, "").replace(",", ".") : v).trim();
