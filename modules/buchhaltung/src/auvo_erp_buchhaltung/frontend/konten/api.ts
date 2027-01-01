// Datenzugriff für die Konten (/api/buchhaltung/konten).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Group = "income" | "expense" | "neutral" | "private";
export const GROUP_LABEL: Record<Group, string> = {
  income: "Einnahmen",
  expense: "Ausgaben",
  neutral: "Nicht gewinnwirksam",
  private: "Privat",
};

export type Account = {
  number: string;
  label: string;
  eur_code: string | null;
  eur_label: string | null;
  group: Group | null;
  own: boolean;
  changed: boolean;
  hidden: boolean;
  standard_label: string | null;
  standard_eur_code: string | null;
};
export type EurCode = { code: string; label: string; group: Group; group_label: string };
export type AccountFilter = { q?: string; group?: Group; hidden?: boolean; changed?: boolean };

const KEY = ["buchhaltung", "konten"];
const BASE = "/api/buchhaltung/konten";

export function useAccounts(filter: AccountFilter) {
  return useQuery({
    queryKey: [...KEY, "accounts", filter],
    queryFn: () => http.get<Account[]>(`${BASE}/accounts${query(filter)}`),
    placeholderData: (prev) => prev,
  });
}

export function useEurCodes() {
  return useQuery({ queryKey: [...KEY, "eur-codes"], queryFn: () => http.get<EurCode[]>(`${BASE}/eur-codes`), staleTime: Infinity });
}

function useChange<A>(fn: (a: A) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => client.invalidateQueries({ queryKey: KEY }) });
}

export type AccountPatch = { label?: string | null; eur_code?: string | null; hidden?: boolean };

export function useCreateAccount() {
  return useChange((body: { number: string; label: string; eur_code: string }) => http.post<Account>(`${BASE}/accounts`, body));
}

export function useUpdateAccount() {
  return useChange(({ number, ...body }: AccountPatch & { number: string }) => http.patch<Account>(`${BASE}/accounts/${number}`, body));
}

export function useResetAccount() {
  return useChange((number: string) => http.del(`${BASE}/accounts/${number}/changes`));
}
