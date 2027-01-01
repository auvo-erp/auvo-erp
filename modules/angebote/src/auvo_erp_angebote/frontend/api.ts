// Datenzugriff und Hilfen für das Modul Angebote (/api/angebote).
import {
  type DocumentLine,
  http,
  type ItemSearch,
  type LineInput,
  type LineItemHit,
  query,
  useMutation,
  useQuery,
  useQueryClient,
  type TaxCase,
} from "@auvo/core";

export type Status = "draft" | "open" | "accepted" | "declined" | "replaced";
export type TextKind = "intro" | "closing" | "line";

export const STATUS_LABEL: Record<Status, string> = {
  draft: "Entwurf",
  open: "Offen",
  accepted: "Angenommen",
  declined: "Abgelehnt",
  replaced: "Ersetzt",
};
export const TEXT_KIND_LABEL: Record<TextKind, string> = {
  intro: "Einleitung",
  closing: "Schlusstext",
  line: "Position",
};
export type VatGroup = { rate: string; net: string; vat: string; gross: string };

export type Quote = {
  id: string;
  number: string | null;
  status: Status;
  expired: boolean;
  version: number;
  replaces_id: string | null;
  replaced_by_id: string | null;
  party_id: string;
  party_name: string;
  contact_id: string | null;
  quote_date: string;
  valid_until: string;
  subject: string | null;
  intro: string | null;
  closing: string | null;
  discount_percent: string;
  lines_gross: string;
  discount_amount: string;
  total_gross: string;
  total_net: string;
  total_vat: string;
  vat_groups: VatGroup[];
  small_business: boolean;
  /** ohne Umsatzsteuer (seit 0.96), bei „exempt“ mit Grund */
  tax_case: TaxCase | null;
  tax_reason: string | null;
  notes: string | null;
  custom: Record<string, unknown>;
  has_pdf: boolean;
  finalized_at: string | null;
  sent_at: string | null;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
  lines: DocumentLine[];
};

/** Stand im Kundenportal (seit 0.86) */
export type Online = {
  /** Portal eingerichtet */
  ready: boolean;
  /** Privatkunde */
  consumer: boolean;
  /** was für Privatkunden noch fehlt */
  gaps: string[];
  sent_to: string | null;
  sent_at: string | null;
  opened_at: string | null;
  answers: { status: "accepted" | "declined"; name: string; comment: string | null; consumer: boolean; answered_at: string }[];
};

export function useOnline(quoteId: string) {
  return useQuery({
    queryKey: [...KEY, "online", quoteId],
    queryFn: () => http.get<Online>(`/api/angebote/quotes/${quoteId}/online`),
  });
}

export type QuoteListItem = {
  id: string;
  number: string | null;
  status: Status;
  expired: boolean;
  version: number;
  party_id: string;
  party_name: string;
  quote_date: string;
  valid_until: string;
  subject: string | null;
  total_gross: string;
  sent_at: string | null;
};
export type QuoteList = { items: QuoteListItem[]; total: number; limit: number; offset: number };

export type QuoteInput = Partial<{
  party_id: string;
  contact_id: string | null;
  quote_date: string;
  valid_until: string;
  subject: string | null;
  intro: string | null;
  closing: string | null;
  discount_percent: string;
  tax_case?: TaxCase | null;
  tax_reason?: string | null;
  notes: string | null;
  custom: Record<string, unknown>;
  lines: LineInput[];
}>;

export type TextBlock = { id: string; name: string; kind: TextKind; text: string; archived_at: string | null };
export type Settings = { validity_days: number; small_business: boolean };

// Aus dem Kern (/api/parties), nur die benötigten Felder
export type PartyContact = {
  id: string;
  first_name: string | null;
  last_name: string;
  email: string | null;
  is_primary: boolean;
};
export type PartyDetail = {
  vat_id?: string | null;
  /** schuldet die Umsatzsteuer selbst (§ 13b UStG, seit 0.96) */
  reverse_charge?: boolean;
  kind?: "company" | "sole_trader" | "person"; id: string; display_name: string; email: string | null; contacts: PartyContact[]; addresses?: { kind: string; country: string; is_default?: boolean }[] };

// ---------- Abfragen ----------

const KEY = ["angebote"] as const;

export type QuoteFilter = {
  q?: string;
  status?: string;
  party_id?: string;
  sort?: string;
  limit?: number;
  offset?: number;
};

/** Zusammenfassung eines Kunden für die Kundenakte (seit 0.3), entschieden seit `since`. */
export type PartyQuoteSummary = {
  open_count: number;
  open_net: string;
  expired_count: number;
  since: string;
  accepted_count: number;
  accepted_net: string;
  declined_count: number;
};

export function usePartyQuoteSummary(partyId: string) {
  return useQuery({
    queryKey: [...KEY, "party-summary", partyId],
    queryFn: () => http.get<PartyQuoteSummary>(`/api/angebote/parties/${partyId}/summary`),
  });
}

/** Annahmequote in ganzen Prozent (null, solange nichts entschieden ist). */
export function acceptanceRate(s: Pick<PartyQuoteSummary, "accepted_count" | "declined_count">): number | null {
  const decided = s.accepted_count + s.declined_count;
  return decided ? Math.round((s.accepted_count / decided) * 100) : null;
}

export function useQuotes(filter: QuoteFilter) {
  return useQuery({
    queryKey: [...KEY, "quotes", filter],
    queryFn: () => http.get<QuoteList>(`/api/angebote/quotes${query(filter)}`),
    placeholderData: (previous) => previous,
  });
}

export function useQuote(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "quote", id],
    queryFn: () => http.get<Quote>(`/api/angebote/quotes/${id}`),
    enabled: !!id,
  });
}

export function useTexts(archived = false) {
  return useQuery({
    queryKey: [...KEY, "texts", archived],
    queryFn: () => http.get<TextBlock[]>(`/api/angebote/texts${query({ archived: archived || undefined })}`),
  });
}

export function useSettings() {
  return useQuery({ queryKey: [...KEY, "settings"], queryFn: () => http.get<Settings>("/api/angebote/settings") });
}

/** Artikelsuche für den Positionseditor (Artikel und Varianten aus dem Modul Artikel). */
export const ITEM_SEARCH: ItemSearch = {
  key: "angebote",
  fn: (q) => http.get<LineItemHit[]>(`/api/angebote/items${query({ q, limit: 10 })}`),
};

export function useParty(id: string | null | undefined) {
  return useQuery({
    queryKey: [...KEY, "party", id],
    queryFn: () => http.get<PartyDetail>(`/api/parties/${id}`),
    enabled: !!id,
  });
}

/** Mutation, die danach alle Angebots-Abfragen neu lädt. */
export function useAngeboteMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => client.invalidateQueries({ queryKey: KEY }),
  });
}

/** Anzeige-Status: offene Angebote nach Ablauf als „Abgelaufen“. */
export function statusLabel(q: { status: Status; expired: boolean }): string {
  return q.expired ? "Abgelaufen" : STATUS_LABEL[q.status];
}

/** Widget „Offene Angebote“ (seit 0.5): Summen über alle Kunden und die nächsten Angebote. */
export type DashboardQuotes = PartyQuoteSummary & {
  items: {
    id: string;
    number: string | null;
    party_id: string;
    party_name: string;
    subject: string | null;
    total_net: string;
    valid_until: string;
    /** Tage bis zum Ablauf; negativ = abgelaufen */
    days_left: number;
  }[];
};

export function useDashboardQuotes(limit: number, includeExpired: boolean) {
  return useQuery({
    queryKey: [...KEY, "dashboard", limit, includeExpired],
    queryFn: () =>
      http.get<DashboardQuotes>(`/api/angebote/dashboard${query({ limit, include_expired: includeExpired })}`),
  });
}
