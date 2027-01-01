// Datenzugriff für Kleinbelege (/api/eingangsrechnungen/receipts, seit 0.66).
import { fromInput, http, query, useQuery } from "@auvo/core";

import { BASE, type Invoice, type InvoiceFile, type Line, type PaidWith, useEiMutation } from "./api";

export type Category = { key: string; label: string; account: string | null; account_label: string | null };
export type ReceiptOptions = { categories: Category[]; suppliers: { name: string; category: string | null }[] };
export type Duplicate = { id: string; number: string | null };
export type ReceiptDraft = {
  id: string;
  supplier: string;
  day: string | null;
  total_gross: string;
  paid_with: PaidWith;
  notes: string | null;
  lines: Line[];
  file: InvoiceFile | null;
  errors: string[];
  warnings: string[];
};
export type BookResult = {
  booked: number;
  failed: { id: string; supplier: string; message: string }[];
  notices: string[];
};
export type ReceiptInput = {
  supplier: string;
  day: string;
  category: string;
  paid_with: PaidWith;
  amounts: { tax_rate: string; gross: string }[];
  notes: string | null;
};

const URL = `${BASE}/receipts`;
const KEY = ["eingangsrechnungen", "receipts"] as const;

/** Betrag über 0 mit höchstens zwei Nachkommastellen, sonst null. */
export function amountOf(value: string): string | null {
  const v = fromInput(value);
  return v && /^\d+(\.\d{1,2})?$/.test(v) && Number(v) > 0 ? v : null;
}

/** Summe gültiger Beträge in Euro (gerechnet in Cent). */
export function sumOf(values: string[]): number {
  return values.reduce((s, v) => s + Math.round(Number(amountOf(v) ?? 0) * 100), 0) / 100;
}

export function useReceiptOptions() {
  return useQuery({ queryKey: [...KEY, "options"], queryFn: () => http.get<ReceiptOptions>(`${URL}/options`) });
}

export function useReceiptDrafts() {
  return useQuery({ queryKey: [...KEY, "drafts"], queryFn: () => http.get<ReceiptDraft[]>(`${URL}/drafts`) });
}

export function useDuplicates(supplier: string, day: string, gross: number) {
  return useQuery({
    queryKey: [...KEY, "duplicates", supplier, day, gross],
    queryFn: () => http.get<Duplicate[]>(`${URL}/duplicates${query({ supplier, day, gross: gross.toFixed(2) })}`),
    enabled: supplier.length > 1 && !!day && gross > 0,
  });
}

export function useSaveReceipt() {
  return useEiMutation(({ data, file }: { data: ReceiptInput; file: File }) => {
    const form = new FormData();
    form.append("data", JSON.stringify(data));
    form.append("file", file);
    return http.upload<Invoice>(URL, form);
  });
}

export function useBookReceipts() {
  return useEiMutation((ids: string[]) => http.post<BookResult>(`${URL}/book`, { ids }));
}
