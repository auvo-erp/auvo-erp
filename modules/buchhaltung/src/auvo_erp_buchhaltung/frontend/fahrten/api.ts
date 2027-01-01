// Datenzugriff für die Fahrtenliste (/api/buchhaltung/fahrten, seit 0.67).
import { fromInput, http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type TripInput = {
  day: string;
  destination: string;
  purpose: string;
  /** Kilometer wie eingegeben: einfache Strecke (mit `round_trip`) oder ganze Fahrt */
  distance: string;
  round_trip: boolean;
  party_id: string | null;
};
export type Trip = TripInput & { id: string; party_name: string | null; km: string; amount: string };
export type Trips = { year: number; rate: string; closed: boolean; km: string; amount: string; trips: Trip[] };
export type Place = Omit<TripInput, "day"> & { party_name: string | null; count: number };

// unter dem Schlüssel des Moduls: Änderungen laden auch die EÜR neu
const KEY = ["buchhaltung"];
export const BASE = "/api/buchhaltung/fahrten";
export const RATE = 0.3;

/** Kilometer über 0 mit höchstens einer Nachkommastelle, sonst null. */
export function kmOf(value: string): string | null {
  const v = fromInput(value.replace(/km/i, ""));
  return v && /^\d{1,4}(\.\d)?$/.test(v) && Number(v) > 0 && Number(v) <= 5000 ? v : null;
}

/** Gespeicherte Kilometer für das Eingabefeld: "12.0" → "12", "12.5" → "12,5". */
export function kmInput(v: string | undefined): string {
  return v ? String(Number(v)).replace(".", ",") : "";
}

export function drivenKm(distance: string, roundTrip: boolean): number {
  return (Math.round(Number(kmOf(distance) ?? 0) * 10) * (roundTrip ? 2 : 1)) / 10;
}

export function formatKm(v: string | number): string {
  return `${Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 })} km`;
}

export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function useTrips(year: number) {
  return useQuery({
    queryKey: [...KEY, "fahrten", year],
    queryFn: () => http.get<Trips>(`${BASE}${query({ year })}`),
    placeholderData: (prev) => prev,
  });
}

export function usePlaces() {
  return useQuery({ queryKey: [...KEY, "fahrten", "ziele"], queryFn: () => http.get<Place[]>(`${BASE}/ziele`) });
}

function useChange<A, R>(fn: (a: A) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

const confirmed = (yes: boolean) => query({ confirm_closed: yes ? "true" : undefined });

export function useSaveTrip() {
  return useChange(({ id, body, confirm }: { id?: string; body: TripInput; confirm: boolean }) =>
    id
      ? http.put<Trip>(`${BASE}/${id}${confirmed(confirm)}`, body)
      : http.post<Trip>(`${BASE}${confirmed(confirm)}`, body),
  );
}

export function useDeleteTrip() {
  return useChange(({ id, confirm }: { id: string; confirm: boolean }) => http.del(`${BASE}/${id}${confirmed(confirm)}`));
}
