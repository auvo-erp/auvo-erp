// Dolibarr-Import: Status, Schritte (Probelauf/Übernahme), Rechnungen in Paketen.
import { http, useQuery } from "@auvo/core";

export type EntryStatus = "created" | "changed" | "unchanged" | "rejected" | "skipped";

export const STATUS_LABEL: Record<EntryStatus, string> = {
  created: "neu",
  changed: "geändert",
  unchanged: "unverändert",
  rejected: "abgelehnt",
  skipped: "nicht übernommen",
};
const STATUS_ORDER: EntryStatus[] = ["created", "changed", "unchanged", "rejected", "skipped"];

export type ExtraField = {
  id: string;
  entity: "party" | "contact";
  label: string;
  key: string;
  dolibarr_type: string;
  field_type: string | null;
  note: string | null;
};

export type Status = {
  configured: boolean;
  documents_configured: boolean;
  connected: boolean;
  error: string | null;
  documents?: boolean;
  documents_denied?: boolean;
  counts?: Record<
    | "parties"
    | "customers"
    | "suppliers"
    | "contacts"
    | "items"
    | "variants"
    | "invoices"
    | "drafts"
    | "bank_accounts",
    number
  >;
  extrafields?: ExtraField[];
  customer_numbers?: { last: number; format: string } | null;
  invoice_numbers?: { mask: string; last: number | null } | null;
};

export type Entry = {
  dolibarr_id: number;
  ref: string;
  name: string;
  status: EntryStatus;
  messages: string[];
  changes: string[];
};

export type Report = {
  applied: boolean;
  counts: Partial<Record<EntryStatus, number>>;
  notes: string[];
  entries: Entry[];
  total: number;
  next_offset: number | null;
};

export type Step = "customers" | "items" | "invoices" | "bank-accounts";

export function useStatus() {
  return useQuery({
    queryKey: ["dolibarr", "status"],
    queryFn: () => http.get<Status>("/api/dolibarr/status"),
    staleTime: 60_000,
  });
}

/** Übernehmbare Zusatzfelder (vorausgewählt: alle). */
export function importableFields(status: Status | undefined): ExtraField[] {
  return (status?.extrafields ?? []).filter((f) => f.field_type !== null);
}

/** Zähler als Text, z. B. „3 neu · 1 abgelehnt“. */
export function summary(counts: Report["counts"]): string {
  const parts = STATUS_ORDER.filter((s) => counts[s]).map((s) => `${counts[s]} ${STATUS_LABEL[s]}`);
  return parts.length ? parts.join(" · ") : "keine Datensätze";
}

/** Berichte mehrerer Pakete zusammenführen. */
export function mergeReports(a: Report | null, b: Report): Report {
  if (!a) return b;
  const counts: Report["counts"] = { ...a.counts };
  for (const [k, v] of Object.entries(b.counts) as [EntryStatus, number][]) counts[k] = (counts[k] ?? 0) + v;
  return {
    applied: b.applied,
    counts,
    notes: [...a.notes, ...b.notes],
    entries: [...a.entries, ...b.entries],
    total: b.total || a.total,
    next_offset: b.next_offset,
  };
}

/** Abgelehnte zuerst, dann Hinweise; Unveränderte nur auf Wunsch. */
export function visibleEntries(entries: Entry[], showUnchanged: boolean): Entry[] {
  const rank = (e: Entry) => (e.status === "rejected" ? 0 : e.status === "skipped" ? 2 : 1);
  return entries
    .filter((e) => showUnchanged || e.status !== "unchanged" || e.messages.length > 0)
    .sort((x, y) => rank(x) - rank(y));
}

export function runStep(step: Exclude<Step, "invoices">, apply: boolean, body: Record<string, unknown> = {}) {
  return http.post<Report>(`/api/dolibarr/${step}`, { ...body, apply });
}

/** „100001, 000002 x“ → ["100001", "000002", "x"]: Trennzeichen Komma, Semikolon, Leerraum. */
export function parseNumbers(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).filter(Boolean))];
}

/** Rechnungen in Paketen; danach (bei Übernahme) den Nummernkreis anpassen. */
export async function runInvoices(
  apply: boolean,
  onProgress: (done: number, total: number) => void,
  skip: string[] = [],
): Promise<Report> {
  let report: Report | null = null;
  let offset: number | null = 0;
  while (offset !== null) {
    const part: Report = await http.post<Report>("/api/dolibarr/invoices", { apply, offset, skip });
    report = mergeReports(report, part);
    offset = part.next_offset;
    onProgress(offset ?? part.total, part.total);
  }
  const finish = await http.post<Report>("/api/dolibarr/invoices/finish", { apply, skip });
  return mergeReports(report, finish);
}
