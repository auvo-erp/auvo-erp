// Datenzugriff Zeiten (/api/zeiten).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Activity = { id: string; name: string; active: boolean };
export type Entry = {
  id: string;
  day: string;
  started_at: string | null;
  /** null: die Uhr läuft */
  minutes: number | null;
  activity_id: string;
  activity: string;
  note: string | null;
  party_id: string | null;
  party_name: string | null;
  order_id: string | null;
  order_number: string | null;
  order_subject: string | null;
  user_name: string | null;
  own: boolean;
};
export type Timer = { now: string; entry: Entry | null };
export type Entries = { total: number; minutes: number; entries: Entry[] };
export type OrderChoice = {
  id: string;
  number: string | null;
  subject: string | null;
  party_id: string;
  party_name: string;
  status: string;
};
export type NamedMinutes = { id: string | null; name: string; minutes: number };
export type Result = {
  gross: boolean;
  value: string;
  minutes: number;
  planned: number | null;
  material: string | null;
  material_estimated: boolean;
  missing_prices: number;
  labor: string | null;
  rest: string;
  profit: string | null;
  per_hour: string | null;
};
export type OrderTimes = Result & { hourly_rate: string | null; activities: NamedMinutes[] };
export type Period = { start: string; minutes: number; order_minutes: number };
export type Report = {
  minutes: number;
  order_minutes: number;
  activities: NamedMinutes[];
  parties: NamedMinutes[];
  weeks: Period[];
  months: Period[];
};
export type OrderResult = Result & {
  id: string;
  number: string | null;
  subject: string | null;
  party_name: string;
  order_date: string;
};

export type WorkInput = { activity_id: string; note: string | null; party_id: string | null; order_id: string | null };
export type EntryInput = WorkInput & { day: string; minutes: number; start: string | null };
export type StartInput = Partial<WorkInput>;
export type EntryFilter = {
  since?: string;
  until?: string;
  order_id?: string;
  party_id?: string;
  limit?: number;
  offset?: number;
};

const KEY = ["zeiten"];
const BASE = "/api/zeiten";

export function useActivities() {
  return useQuery({ queryKey: [...KEY, "taetigkeiten"], queryFn: () => http.get<Activity[]>(`${BASE}/activities`) });
}

/** Laufende Uhr mit dem Unterschied zwischen Server- und Geräteuhr. */
export function useTimer() {
  return useQuery({
    queryKey: [...KEY, "uhr"],
    queryFn: async () => {
      const t = await http.get<Timer>(`${BASE}/timer`);
      return { entry: t.entry, offset: new Date(t.now).getTime() - Date.now() };
    },
    // auf einem anderen Gerät gestartet oder angehalten
    refetchInterval: 60_000,
    refetchOnWindowFocus: "always",
  });
}

export function useEntries(filter: EntryFilter) {
  return useQuery({
    queryKey: [...KEY, "liste", filter],
    queryFn: () => http.get<Entries>(`${BASE}/entries${query(filter)}`),
    placeholderData: (prev) => prev,
  });
}

export function useOrderChoices(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "auftraege", q],
    queryFn: () => http.get<OrderChoice[]>(`${BASE}/order-choices${query({ q })}`),
    placeholderData: (prev) => prev,
    enabled,
  });
}

export function useOrderTimes(id: string) {
  return useQuery({ queryKey: [...KEY, "auftrag", id], queryFn: () => http.get<OrderTimes>(`${BASE}/orders/${id}`) });
}

export function useReport(range: { since: string; until: string }) {
  return useQuery({
    queryKey: [...KEY, "auswertung", range],
    queryFn: () => http.get<Report>(`${BASE}/report${query(range)}`),
    placeholderData: (prev) => prev,
  });
}

export function useOrderResults(range: { since: string; until: string }, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "ergebnisse", range],
    queryFn: () => http.get<{ hourly_rate: string | null; orders: OrderResult[] }>(`${BASE}/report/orders${query(range)}`),
    placeholderData: (prev) => prev,
    enabled,
  });
}

export function exportCsv(range: { since: string; until: string }) {
  return http.blob(`${BASE}/entries.csv${query(range)}`);
}

function useChange<A, R>(fn: (a: A) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    // auch nach einem Fehler: Die Uhr kann auf einem anderen Gerät angehalten worden sein
    onSettled: () => client.invalidateQueries({ queryKey: KEY }),
  });
}

export function useStart() {
  return useChange((body: StartInput) => http.post<Timer>(`${BASE}/timer/start`, body));
}

export function useStop() {
  return useChange((minutes: number | null) => http.post<Entry>(`${BASE}/timer/stop`, { minutes }));
}

export function useUpdateTimer() {
  return useChange((body: WorkInput) => http.put<Timer>(`${BASE}/timer`, body));
}

export function useSaveEntry() {
  return useChange(({ id, body }: { id?: string; body: EntryInput }) =>
    id ? http.put<Entry>(`${BASE}/entries/${id}`, body) : http.post<Entry>(`${BASE}/entries`, body),
  );
}

export function useDeleteEntry() {
  return useChange((id: string) => http.del(`${BASE}/entries/${id}`));
}

export function useSetPlan(id: string) {
  return useChange((minutes: number | null) => http.put<OrderTimes>(`${BASE}/orders/${id}/plan`, { minutes }));
}

export function useSaveActivity() {
  return useChange(({ id, ...body }: { id?: string; name: string; active: boolean }) =>
    id ? http.put<Activity>(`${BASE}/activities/${id}`, body) : http.post<Activity>(`${BASE}/activities`, body),
  );
}
