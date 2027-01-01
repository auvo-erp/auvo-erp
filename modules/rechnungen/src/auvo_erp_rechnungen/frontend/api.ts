// Datenzugriff und Hilfen für das Modul Rechnungen (/api/rechnungen).
import {
  type BadgeTone,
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

export type Status = "draft" | "open" | "partial" | "paid" | "cancelled";
export type Kind = "invoice" | "advance" | "final" | "cancellation" | "credit_note";
export type TextKind = "intro" | "closing" | "line";
/** Ausbuchung eines Restbetrags (seit 0.4): zählt zum Ausgleich, ist aber kein Geldeingang. */
export type WriteOffReason = "skonto" | "bad_debt" | "write_off";
export type PaymentMethod = "transfer" | "cash" | "card" | "paypal" | "other" | "offset" | WriteOffReason;

export const STATUS_LABEL: Record<Status, string> = {
  draft: "Entwurf",
  open: "Offen",
  partial: "Teilweise bezahlt",
  paid: "Bezahlt",
  cancelled: "Storniert",
};
export const KIND_LABEL: Record<Kind, string> = {
  invoice: "Rechnung",
  advance: "Abschlagsrechnung",
  final: "Schlussrechnung",
  cancellation: "Stornorechnung",
  credit_note: "Rechnungskorrektur",
};
/** Arten, die sich per Rechnungskorrektur korrigieren lassen. */
export const CORRECTABLE: Kind[] = ["invoice", "advance", "final"];
export const TEXT_KIND_LABEL: Record<TextKind, string> = {
  intro: "Einleitung",
  closing: "Schlusstext",
  line: "Position",
};
export const METHOD_LABEL: Record<PaymentMethod, string> = {
  transfer: "Überweisung",
  cash: "Bar",
  card: "Karte",
  paypal: "PayPal",
  other: "Sonstige",
  offset: "Verrechnung",
  skonto: "Skonto (ausgebucht)",
  bad_debt: "Forderungsausfall (ausgebucht)",
  write_off: "Ausgebucht",
};
/** Herkunft von Zahlungen aus anderen Modulen; unbekannte zeigen die Modul-ID. */
export const SOURCE_LABEL: Record<string, string> = { bank: "Kontoauszug", maerkte: "Markt" };

export function sourceLabel(source: string | null): string | null {
  return source ? (SOURCE_LABEL[source] ?? source) : null;
}

export const WRITE_OFF_LABEL: Record<WriteOffReason, string> = {
  skonto: "Skonto",
  bad_debt: "Forderungsausfall",
  write_off: "Sonstiges (Grund angeben)",
};
export const WRITE_OFFS = Object.keys(WRITE_OFF_LABEL) as WriteOffReason[];

/**
 * Vorschlag „Rest als Skonto ausbuchen“: Rechnung mit Skonto, Zahlung innerhalb der Frist und
 * der Rest danach höchstens so groß wie der Skontobetrag (Cent-Abweichungen inklusive).
 */
export function suggestsSkonto(
  inv: Pick<Invoice, "skonto_amount" | "skonto_until" | "amount_due" | "paid_amount">,
  paidOn: string,
  amount: number,
): boolean {
  if (!inv.skonto_amount || !inv.skonto_until || paidOn > inv.skonto_until || !(amount > 0)) return false;
  const rest = Math.round((openAmount(inv) - amount) * 100) / 100;
  return rest > 0 && rest <= Number(inv.skonto_amount) + 0.05;
}
/** Von Hand erfassbar (Verrechnung entsteht nur beim Festschreiben einer Rechnungskorrektur). */
export const MANUAL_METHODS: PaymentMethod[] = ["transfer", "cash", "card", "paypal", "other"];

export type VatGroup = { rate: string; net: string; vat: string; gross: string };
export type Deduction = {
  advance_id: string;
  advance_number: string;
  advance_date: string;
  gross: string;
  net: string;
  vat: string;
};
export type Payment = {
  id: string;
  paid_on: string;
  amount: string;
  method: PaymentMethod;
  note: string | null;
  related_invoice_id: string | null;
  // Herkunft aus einem anderen Modul, z. B. "bank" (Kontoauszug)
  source: string | null;
  created_at: string;
};

export type CreditRef = { id: string; number: string | null; status: Status; invoice_date: string; total_gross: string };

export type Invoice = {
  id: string;
  number: string | null;
  kind: Kind;
  status: Status;
  party_id: string;
  party_name: string;
  contact_id: string | null;
  invoice_date: string;
  service_date: string;
  service_date_end: string | null;
  payment_terms_days: number;
  due_date: string;
  skonto_percent: string | null;
  skonto_days: number | null;
  /** berechnet: Skontobetrag und letzter Tag mit Skonto */
  skonto_amount: string | null;
  skonto_until: string | null;
  customer_reference: string | null;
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
  deducted_gross: string;
  amount_due: string;
  paid_amount: string;
  overdue: boolean;
  small_business: boolean;
  /** ohne Umsatzsteuer (seit 0.96), bei „exempt“ mit Grund */
  tax_case: TaxCase | null;
  tax_reason: string | null;
  notes: string | null;
  custom: Record<string, unknown>;
  order_id: string | null;
  order_number: string | null;
  /** Teilrechnung (seit 0.100) */
  partial?: boolean;
  cancels_id: string | null;
  cancels_number: string | null;
  cancelled_by_id: string | null;
  cancelled_by_number: string | null;
  credit_notes: CreditRef[];
  pdf_sha256: string | null;
  legacy: boolean;
  finalized_at: string | null;
  sent_at: string | null;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
  lines: DocumentLine[];
  deductions: Deduction[];
  payments: Payment[];
  dunning_level: number;
  last_dunned_at: string | null;
  dunning_block: string | null;
  dunnings: DunningRef[];
  /** E-Rechnung (seit 0.8): Format (null = wie beim Kunden), abweichende Leitweg-ID, Dateien */
  einvoice_format: EInvoiceFormat | null;
  leitweg_id: string | null;
  files: InvoiceFile[];
  /** Nachweise für steuerfreie Lieferungen (seit 0.98) */
  proofs: Proof[];
  proof_needed: boolean;
};

export type ProofKind = "entry" | "export" | "other";
export type Proof = { id: string; kind: ProofKind; filename: string; size: number; created_at: string };
export const PROOF_LABEL: Record<ProofKind, string> = {
  entry: "Gelangensnachweis (EU)",
  export: "Ausfuhrnachweis (Drittland)",
  other: "Sonstiger Nachweis",
};
export const MAX_PROOF_MB = 20;

export function uploadProof(invoiceId: string, file: File, kind: ProofKind) {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return http.upload<Proof>(`/api/rechnungen/invoices/${invoiceId}/proofs`, form);
}

export type EInvoiceFormat = "pdf" | "zugferd" | "xrechnung";
export const EINVOICE_LABEL: Record<EInvoiceFormat, string> = {
  pdf: "Nur PDF",
  zugferd: "ZUGFeRD",
  xrechnung: "XRechnung",
};

/** Erste Auswahl „wie beim Kunden“ im Rechnungsformular, mit dem Format, das dann gilt. */
export function partyFormatLabel(
  partyFormat: EInvoiceFormat | "standard" | undefined,
  defaultFormat: EInvoiceFormat | undefined,
): string {
  if (!partyFormat) return "Wie beim Kunden";
  if (partyFormat !== "standard") return `Wie beim Kunden (${EINVOICE_LABEL[partyFormat]})`;
  return defaultFormat ? `Wie beim Kunden (Standard: ${EINVOICE_LABEL[defaultFormat]})` : "Wie beim Kunden (Standard)";
}

/** Datei zur Rechnung (z. B. XRechnung, Prüfbericht) (z. B. XRechnung, Prüfbericht). */
export type InvoiceFile = {
  id: string;
  source: string;
  role: "einvoice" | "report";
  label: string;
  filename: string;
  send: boolean;
  created_at: string;
};

/** Ergebnis von „E-Rechnung prüfen“ je Modul mit Haken. */
export type EInvoiceCheck = { errors: string[]; warnings: string[]; summary: string | null };


export type InvoiceListItem = {
  id: string;
  number: string | null;
  kind: Kind;
  status: Status;
  party_id: string;
  party_name: string;
  invoice_date: string;
  due_date: string;
  subject: string | null;
  customer_reference: string | null;
  order_number: string | null;
  /** Teilrechnung (seit 0.100) */
  partial?: boolean;
  total_gross: string;
  amount_due: string;
  paid_amount: string;
  overdue: boolean;
  dunning_level: number;
  dunning_block: string | null;
  sent_at: string | null;
};
export type InvoiceList = {
  items: InvoiceListItem[];
  total: number;
  limit: number;
  offset: number;
  open_total: string;
  /** Rechnungen ohne Nachweis der steuerfreien Lieferung, unabhängig vom Filter (seit 0.98) */
  proofs_missing: number;
};

export type InvoiceInput = Partial<{
  kind: Kind;
  party_id: string;
  contact_id: string | null;
  invoice_date: string;
  service_date: string;
  service_date_end: string | null;
  payment_terms_days: number;
  due_date: string;
  skonto_percent: string | null;
  skonto_days: number | null;
  customer_reference: string | null;
  subject: string | null;
  intro: string | null;
  closing: string | null;
  discount_percent: string;
  tax_case?: TaxCase | null;
  tax_reason?: string | null;
  notes: string | null;
  custom: Record<string, unknown>;
  /** `id`: gespeicherte Position, behält in Teilrechnungen den Bezug zum Auftrag */
  lines: (LineInput & { id?: string })[];
  advance_ids: string[];
  einvoice_format: EInvoiceFormat | null;
  leitweg_id: string | null;
}>;

export type OrderHit = {
  id: string;
  number: string | null;
  status: string;
  order_date: string;
  delivery_date: string | null;
  subject: string | null;
  total_gross: string;
  invoiced: boolean;
};
/** Teilrechnungen zu einem Auftrag (seit 0.100), für die Auswahl vor dem Anlegen */
export type PartialLine = {
  line_id: string;
  name: string | null;
  unit: string | null;
  ordered: string;
  delivered: string;
  /** schon berechnet, samt Entwürfen */
  billed: string;
  open: string;
  suggested: string;
};
export type PartialState = { allowed: boolean; started: boolean; problem: string | null; lines: PartialLine[] };

export function usePartialState(orderId: string) {
  return useQuery({
    queryKey: [...KEY, "from-order", orderId],
    queryFn: () => http.get<PartialState>(`/api/rechnungen/invoices/from-order/${orderId}`),
    staleTime: 0,
  });
}

/** Bezeichnung des Belegs; eine Teilrechnung ist eine Rechnung über einen Teil des Auftrags. */
export const kindLabel = (x: { kind: Kind; partial?: boolean }) => (x.partial ? "Teilrechnung" : KIND_LABEL[x.kind]);

export type AdvanceHit = {
  id: string;
  number: string;
  invoice_date: string;
  order_number: string | null;
  total_gross: string;
  total_net: string;
  total_vat: string;
};
export type TextBlock = { id: string; name: string; kind: TextKind; text: string; archived_at: string | null };
export type Settings = { small_business: boolean; has_iban: boolean };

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
  id: string;
  display_name: string;
  email: string | null;
  /** E-Mail für Rechnungen (Kern 0.25) */
  invoice_email?: string | null;
  payment_terms_days: number;
  contacts: PartyContact[];
  addresses?: { kind: string; country: string; is_default?: boolean }[];
  /** „standard“ = Einstellung der Rechnungen (Kern 0.37) */
  invoice_format?: EInvoiceFormat | "standard";
  leitweg_id?: string | null;
};

/** Empfänger für Rechnungen und Mahnungen: E-Mail für Rechnungen, sonst Ansprechpartner, sonst Kunde. */
export function invoiceRecipient(party: PartyDetail | undefined, contactId: string | null | undefined): string {
  if (party?.invoice_email) return party.invoice_email;
  const contact = party?.contacts.find((c) => c.id === contactId);
  return contact?.email ?? party?.email ?? "";
}

// ---------- Abfragen ----------

const KEY = ["rechnungen"] as const;

// ---------- Mahnwesen ----------

export type DunningStatus = "draft" | "issued" | "cancelled";
export const DUNNING_STATUS_LABEL: Record<DunningStatus, string> = {
  draft: "Entwurf",
  issued: "Ausgestellt",
  cancelled: "Storniert",
};
export const DUNNING_TONE: Record<DunningStatus, BadgeTone> = { draft: "neutral", issued: "info", cancelled: "cancelled" };
export type DunningRef = {
  id: string;
  number: string | null;
  status: DunningStatus;
  level: number;
  level_name: string;
  dunning_date: string;
};
export type DunningItem = {
  invoice_id: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  amount_due: string;
  paid_amount: string;
  open_amount: string;
  interest_from: string | null;
  interest_days: number;
  interest: string;
  flat_fee: string;
};
type DunningSums = { open_total: string; interest_total: string; flat_fee_total: string; fee: string; total: string };
export type ProposalGroup = DunningSums & {
  party_id: string;
  party_name: string;
  level: number;
  level_name: string;
  consumer: boolean;
  items: DunningItem[];
};
export type Dunning = DunningSums & {
  id: string;
  number: string | null;
  status: DunningStatus;
  party_id: string;
  party_name: string;
  contact_id: string | null;
  level: number;
  level_name: string;
  dunning_date: string;
  deadline: string;
  intro: string | null;
  closing: string | null;
  consumer: boolean;
  notes: string | null;
  pdf_sha256: string | null;
  issued_at: string | null;
  sent_at: string | null;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
  items: DunningItem[];
};
export type DunningListItem = Pick<
  Dunning,
  "id" | "number" | "status" | "party_id" | "party_name" | "level" | "level_name" | "dunning_date" | "deadline" | "total" | "sent_at"
>;
export type DunningList = { items: DunningListItem[]; total: number; limit: number; offset: number };
export type DunningLevel = {
  id?: string;
  level: number;
  name: string;
  days: number;
  deadline_days: number;
  fee: string;
  interest: boolean;
  flat_fee: boolean;
  intro: string | null;
  closing: string | null;
};
export type BaseRate = { id: string; valid_from: string; rate: string };

export function useProposals(on: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "proposals", on],
    queryFn: () => http.get<ProposalGroup[]>(`/api/rechnungen/dunning/proposals${query({ on })}`),
    enabled,
  });
}

export function useDunnings(filter: { status?: string; party_id?: string; q?: string; offset?: number; limit?: number }) {
  return useQuery({
    queryKey: [...KEY, "dunnings", filter],
    queryFn: () => http.get<DunningList>(`/api/rechnungen/dunnings${query(filter)}`),
    placeholderData: (previous) => previous,
  });
}

export function useDunning(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "dunning", id],
    queryFn: () => http.get<Dunning>(`/api/rechnungen/dunnings/${id}`),
    enabled: !!id,
  });
}

export function useDunningLevels() {
  return useQuery({ queryKey: [...KEY, "levels"], queryFn: () => http.get<DunningLevel[]>("/api/rechnungen/dunning-levels") });
}

export function useBaseRates() {
  return useQuery({ queryKey: [...KEY, "base-rates"], queryFn: () => http.get<BaseRate[]>("/api/rechnungen/base-rates") });
}

/** Gewählte Rechnungen des Mahnlaufs: Anzahl, Mahnungen (Kunde und Stufe) und Gesamtbetrag. */
export function selectionSummary(groups: ProposalGroup[], selected: Set<string>) {
  let invoices = 0;
  let dunnings = 0;
  let total = 0;
  for (const g of groups) {
    const chosen = g.items.filter((i) => selected.has(i.invoice_id));
    if (chosen.length === 0) continue;
    dunnings += 1;
    invoices += chosen.length;
    total += chosen.reduce((sum, i) => sum + Number(i.open_amount) + Number(i.interest) + Number(i.flat_fee), Number(g.fee));
  }
  return { invoices, dunnings, total: Math.round(total * 100) / 100 };
}

/** Mahnstufen für PUT: ohne ID, Stufen neu von 1 an durchnummeriert. */
export function levelsPayload(levels: DunningLevel[]): Omit<DunningLevel, "id">[] {
  return levels.map(({ id: _id, ...rest }, i) => ({ ...rest, level: i + 1 }));
}

export type InvoiceFilter = {
  q?: string;
  status?: string;
  kind?: string;
  party_id?: string;
  order_id?: string;
  date_from?: string;
  date_to?: string;
  sort?: string;
  limit?: number;
  offset?: number;
};

export function useInvoices(filter: InvoiceFilter) {
  return useQuery({
    queryKey: [...KEY, "invoices", filter],
    queryFn: () => http.get<InvoiceList>(`/api/rechnungen/invoices${query(filter)}`),
    placeholderData: (previous) => previous,
  });
}

/** Zusammenfassung eines Kunden für die Kundenakte (seit 0.6, erweitert 0.7). */
export type PartySummary = {
  open_total: string;
  open_count: number;
  overdue_total: string;
  overdue_count: number;
  blocked_count: number;
  /** dieses Jahr zuerst, dann die 4 Jahre davor */
  revenue: { year: number; net: string }[];
  /** Zahlungsverhalten der letzten 24 Monate (vollständig bezahlte Rechnungen) */
  paid_count: number;
  /** Median der Tage vom Rechnungsdatum bis zum letzten Geldeingang */
  payment_days_median: number | null;
  on_time_percent: number | null;
  /** Rechnung mit der längsten Zahlungsdauer (zum Nachprüfen) */
  slowest_invoice: { id: string; number: string | null; days: number } | null;
  last_dunning: { id: string; number: string | null; level: number; level_name: string; dunning_date: string } | null;
};

export function usePartySummary(partyId: string) {
  return useQuery({
    queryKey: [...KEY, "party-summary", partyId],
    queryFn: () => http.get<PartySummary>(`/api/rechnungen/parties/${partyId}/summary`),
  });
}

export function useInvoice(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "invoice", id],
    queryFn: () => http.get<Invoice>(`/api/rechnungen/invoices/${id}`),
    enabled: !!id,
  });
}

export function useOrdersOfParty(partyId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "orders", partyId],
    queryFn: () => http.get<OrderHit[]>(`/api/rechnungen/orders${query({ party_id: partyId ?? "" })}`),
    enabled: enabled && !!partyId,
  });
}

export function useAdvancesOfParty(partyId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "advances", partyId],
    queryFn: () => http.get<AdvanceHit[]>(`/api/rechnungen/advances${query({ party_id: partyId ?? "" })}`),
    enabled: enabled && !!partyId,
  });
}

export function useTexts(archived = false) {
  return useQuery({
    queryKey: [...KEY, "texts", archived],
    queryFn: () => http.get<TextBlock[]>(`/api/rechnungen/texts${query({ archived: archived || undefined })}`),
  });
}

export function useSettings() {
  return useQuery({ queryKey: [...KEY, "settings"], queryFn: () => http.get<Settings>("/api/rechnungen/settings") });
}

/** Artikelsuche für den Positionseditor (Artikel und Varianten aus dem Modul Artikel). */
export const ITEM_SEARCH: ItemSearch = {
  key: "rechnungen",
  fn: (q) => http.get<LineItemHit[]>(`/api/rechnungen/items${query({ q, limit: 10 })}`),
};

export function useParty(id: string | null | undefined) {
  return useQuery({
    queryKey: [...KEY, "party", id],
    queryFn: () => http.get<PartyDetail>(`/api/parties/${id}`),
    enabled: !!id,
  });
}

/** Mutation, die danach alle Rechnungs-Abfragen neu lädt (auch Aufträge: „Abgerechnet“). */
export function useRechnungenMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: KEY });
      await client.invalidateQueries({ queryKey: ["auftraege"] });
    },
  });
}

// ---------- Hilfen ----------

/** Heutiges Datum als JJJJ-MM-TT (Ortszeit). */
export function today(): string {
  const d = new Date();
  return isoDate(d);
}

function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Fälligkeit = Rechnungsdatum + Zahlungsziel (wie im Backend). */
export function addDays(date: string, days: number): string {
  const [y, m, d] = date.split("-").map(Number);
  return isoDate(new Date(y, m - 1, d + days));
}

/** Offener Betrag (zu zahlen − bezahlt) in Cent genau. */
export function openAmount(inv: { amount_due: string; paid_amount: string }): number {
  return Math.round((Number(inv.amount_due) - Number(inv.paid_amount)) * 100) / 100;
}

/** Dateiname des aufbewahrten PDFs (wie im Backend). */
export function pdfFilename(inv: { kind: Kind; number: string | null; partial?: boolean }): string {
  return `${kindLabel(inv)}_${inv.number ?? "Vorschau"}.pdf`;
}

/** Bezeichnung in Listen und Überschriften, z. B. „Abschlagsrechnung R202600001“. */
export function invoiceTitle(inv: { kind: Kind; number: string | null; partial?: boolean }): string {
  return inv.number ? `${kindLabel(inv)} ${inv.number}` : `${kindLabel(inv)} (Entwurf)`;
}

// ---------- Dashboard (seit 0.10) ----------

export type RevenuePeriod = "month" | "quarter" | "year" | "12m";
export type DashboardOpen = {
  open_total: string;
  open_count: number;
  overdue_total: string;
  overdue_count: number;
  items: {
    id: string;
    number: string | null;
    party_id: string;
    party_name: string;
    due_date: string;
    rest: string;
    /** Tage seit Fälligkeit; 0 oder negativ = noch nicht fällig */
    days_overdue: number;
  }[];
};
export type DashboardRevenue = {
  period: RevenuePeriod;
  date_from: string;
  date_to: string;
  net: string;
  previous_from: string;
  previous_to: string;
  previous_net: string;
  months: { year: number; month: number; net: string }[];
};

export function useDashboardOpen(limit: number, overdueOnly: boolean) {
  return useQuery({
    queryKey: [...KEY, "dashboard-open", limit, overdueOnly],
    queryFn: () =>
      http.get<DashboardOpen>(`/api/rechnungen/dashboard/open${query({ limit, overdue_only: overdueOnly })}`),
  });
}

export function useDashboardRevenue(period: RevenuePeriod) {
  return useQuery({
    queryKey: [...KEY, "dashboard-revenue", period],
    queryFn: () => http.get<DashboardRevenue>(`/api/rechnungen/dashboard/revenue${query({ period })}`),
  });
}

/** Veränderung zum Vorjahreszeitraum in ganzen Prozent; ohne Vorjahresumsatz `null`. */
export function changePercent(net: string, previous: string): number | null {
  const prev = Number(previous);
  if (prev <= 0) return null;
  return Math.round(((Number(net) - prev) / prev) * 100);
}
