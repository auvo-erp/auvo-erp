// Datenzugriff und Hilfen für das Modul Eingangsrechnungen (/api/eingangsrechnungen).
import { fromInput, http, query, setNotices, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Status = "draft" | "open" | "partial" | "paid" | "cancelled";
export type Kind = "invoice" | "credit_note";
export type PaymentMethod = "transfer" | "cash" | "card" | "paypal" | "other" | "offset" | "skonto";

/** Kleinbeleg: womit er schon bezahlt ist (seit 0.66) */
export type PaidWith = "cash" | "card" | "paypal";
export const PAID_WITH_LABEL: Record<PaidWith, string> = { cash: "Bar", card: "Karte", paypal: "PayPal" };

export const STATUS_LABEL: Record<Status, string> = {
  draft: "Entwurf",
  open: "Offen",
  partial: "Teilweise bezahlt",
  paid: "Bezahlt",
  cancelled: "Storniert",
};
export const KIND_LABEL: Record<Kind, string> = { invoice: "Rechnung", credit_note: "Gutschrift" };
export const METHOD_LABEL: Record<PaymentMethod, string> = {
  transfer: "Überweisung",
  cash: "Bar",
  card: "Karte",
  paypal: "PayPal",
  other: "Sonstige",
  offset: "Verrechnung",
  skonto: "Skonto-Abzug",
};
/** Arten, die sich von Hand erfassen lassen (Verrechnung über eigenen Knopf). */
export const MANUAL_METHODS: PaymentMethod[] = ["transfer", "cash", "card", "paypal", "other", "skonto"];
export const SOURCE_LABEL: Record<string, string> = { bank: "Kontoauszug", rechnungsimport: "Rechnungsimport" };

export type Line = {
  position: number;
  name: string;
  supplier_item_number: string | null;
  quantity: string;
  unit: string | null;
  unit_price: string;
  tax_rate: string;
  amount: string;
  gtin: string | null;
  /** Artikelzuordnung (seit 0.4, Modul Artikel) */
  item_id: string | null;
  no_item: boolean;
  item_source: ItemSource | null;
  item_label: string | null;
  /** Konto (seit 0.5, Modul Buchhaltung) */
  account: string | null;
  account_source: AccountSource | null;
  account_label: string | null;
  tax_case: TaxCase | null;
  case_rate: string | null;
};
export type AccountSource = "manual" | "item" | "learned" | "supplier" | "default";
export const ACCOUNT_SOURCE_LABEL: Record<AccountSource, string | null> = {
  manual: null,
  item: "vom Artikel",
  learned: "gelernt",
  supplier: "wie zuletzt beim Lieferanten",
  default: "Standard",
};
/** Umsatzsteuer, die nicht auf dem Beleg steht (seit 0.97) */
export type TaxCase = "eu_service" | "eu_goods" | "third_service" | "domestic" | "import" | "none";
export const TAX_CASES: TaxCase[] = ["eu_service", "eu_goods", "third_service", "domestic", "import", "none"];
/** Diese Steuer schuldet der Betrieb selbst */
export const OWED_CASES: TaxCase[] = ["eu_service", "eu_goods", "third_service", "domestic"];
export const TAX_CASE_LABEL: Record<TaxCase, string> = {
  eu_service: "Leistung aus der EU",
  eu_goods: "Ware aus der EU",
  third_service: "Leistung aus dem Drittland",
  domestic: "§ 13b UStG im Inland",
  import: "Position ist Einfuhrumsatzsteuer",
  none: "keine Steuer geschuldet",
};
export type TaxCaseChange = { tax_case: TaxCase | null; case_rate: string | null };
export type AccountHit = { number: string; label: string; group: string | null };
export type ItemSource = "manual" | "number" | "ean" | "learned";
export const ITEM_SOURCE_LABEL: Record<ItemSource, string | null> = {
  manual: null,
  number: "über Artikelnummer",
  ean: "über EAN",
  learned: "gelernt",
};
export type ItemHit = { id: string; number: string; name: string; unit: string };
export type Tax = { tax_rate: string; net: string; vat: string };
export type InvoiceFile = {
  id: string;
  role: "original" | "attachment";
  filename: string;
  content_type: string;
  size: number;
  sha256: string;
  created_at: string;
};
export type Payment = {
  id: string;
  paid_on: string;
  amount: string;
  method: PaymentMethod;
  note: string | null;
  related_invoice_id: string | null;
  source: string | null;
  source_ref: string | null;
  created_at: string;
};
/** Lieferant laut Beleg, wie ihn der Import erkannt hat. */
export type SupplierData = {
  name: string;
  street: string | null;
  postal_code: string | null;
  city: string | null;
  country: string | null;
  vat_id: string | null;
  tax_number: string | null;
  iban: string | null;
  bic: string | null;
  email: string | null;
  phone: string | null;
  contact_name: string | null;
};
export type SupplierMatchBy = "vat_id" | "tax_number" | "iban" | "email" | "name";
export type SupplierMatch = { id: string; number: string; display_name: string; by: SupplierMatchBy };
export const MATCH_LABEL: Record<SupplierMatchBy, string> = {
  vat_id: "USt-IdNr.",
  tax_number: "Steuernummer",
  iban: "IBAN",
  email: "Mail-Domain",
  name: "Name",
};

export type InvoiceListItem = {
  id: string;
  number: string | null;
  kind: Kind;
  status: Status;
  party_id: string | null;
  supplier: string;
  supplier_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  total_net: string;
  total_gross: string;
  paid_amount: string;
  skonto_until: string | null;
  skonto_amount: string | null;
  overdue: boolean;
  has_file: boolean;
  /** Kleinbeleg, schon bezahlt (seit 0.66); null = normale Rechnung */
  paid_with: PaidWith | null;
};
export type Invoice = InvoiceListItem & {
  supplier_name: string | null;
  service_date: string | null;
  service_date_end: string | null;
  skonto_percent: string | null;
  skonto_days: number | null;
  prices_gross: boolean;
  total_vat: string;
  iban: string | null;
  payment_reference: string | null;
  credit_for_id: string | null;
  credit_for_number: string | null;
  notes: string | null;
  source: string | null;
  source_ref: string | null;
  supplier_data: SupplierData | null;
  supplier_matches: SupplierMatch[];
  booked_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  created_at: string;
  lines: Line[];
  taxes: Tax[];
  files: InvoiceFile[];
  payments: Payment[];
  errors: string[];
  warnings: string[];
  /** einmalige Hinweise anderer Module nach Buchen oder Storno (seit 0.8) */
  notices?: string[];
  open_amount: string;
  /** Artikelzuordnung möglich (Modul Artikel aktiv) */
  items_enabled: boolean;
  /** Kontierung möglich (Modul Buchhaltung aktiv) */
  accounts_enabled: boolean;
  /** Vorschlag für Positionen mit 0 % ohne Angabe zur Steuerschuld (seit 0.97) */
  tax_case_suggestion?: (TaxCaseChange & { reason: string }) | null;
  /** Vermerke „Überweisung vorbereitet“ (seit 0.56) */
  transfers: TransferNote[];
  /** IBAN laut Beleg gegen den Lieferantenstamm (seit 0.58) */
  iban_check: "match" | "differs" | "missing" | null;
};
export type InvoiceList = { items: InvoiceListItem[]; total: number; limit: number; offset: number; open_total: string };
export type PartySummary = {
  count: number;
  open_total: string;
  overdue_total: string;
  years: { year: number; net: string }[];
};
export type CreditTarget = {
  id: string;
  number: string;
  supplier_number: string | null;
  invoice_date: string | null;
  open_amount: string;
};

export const BASE = "/api/eingangsrechnungen";
const KEY = ["eingangsrechnungen"] as const;

export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function openAmount(x: { status: Status; total_gross: string; paid_amount: string }): number {
  if (x.status !== "open" && x.status !== "partial") return 0;
  return Math.round((Number(x.total_gross) - Number(x.paid_amount)) * 100) / 100;
}

// ---------- Rechnen wie im Backend (service.tax_rows), nur für die Vorschau ----------

/** Kaufmännisch auf Cent runden (wie ROUND_HALF_UP), auch bei negativen Beträgen. */
export function cents(value: number): number {
  const sign = value < 0 ? -1 : 1;
  return (sign * Math.round(Math.abs(value) * 100 + 1e-9)) / 100;
}

export type LineDraft = {
  name: string;
  quantity: string;
  unit_price: string;
  tax_rate: string;
  // unverändert zurückgeben (Angaben vom Beleg) bzw. Artikelzuordnung
  supplier_item_number?: string | null;
  unit?: string | null;
  gtin?: string | null;
  item_id?: string | null;
  no_item?: boolean;
  item_source?: ItemSource | null;
  item_label?: string | null;
  account?: string | null;
  account_source?: AccountSource | null;
  account_label?: string | null;
  tax_case?: TaxCase | null;
  case_rate?: string | null;
};

export function lineAmount(line: Pick<LineDraft, "quantity" | "unit_price">): number {
  const q = Number(fromInput(line.quantity) ?? "1");
  const p = Number(fromInput(line.unit_price) ?? "0");
  if (!Number.isFinite(q) || !Number.isFinite(p)) return 0;
  return cents(q * p);
}

export type TaxPreview = { rate: number; net: number; vat: number; computed: number };

/** Netto und Steuer je Satz; `given` = Steuer laut Beleg je Satz (gilt vor der gerechneten). */
export function taxPreview(lines: LineDraft[], pricesGross: boolean, given: Record<string, number | undefined>): TaxPreview[] {
  const sums = new Map<number, number>();
  for (const ln of lines) {
    const rate = Number(fromInput(ln.tax_rate) ?? "0");
    sums.set(rate, cents((sums.get(rate) ?? 0) + lineAmount(ln)));
  }
  return [...sums.entries()]
    .sort((a, b) => b[0] - a[0])
    .map(([rate, total]) => {
      const computed = pricesGross ? cents((total * rate) / (100 + rate)) : cents((total * rate) / 100);
      const vat = given[String(rate)] ?? computed;
      return { rate, net: pricesGross ? cents(total - vat) : total, vat, computed };
    });
}

// ---------- Abfragen ----------

export type ListParams = {
  q?: string;
  status?: string;
  kind?: string;
  party_id?: string;
  sort?: string;
  limit?: number;
  offset?: number;
};

export function useInvoices(params: ListParams) {
  return useQuery({
    queryKey: [...KEY, "list", params],
    queryFn: () => http.get<InvoiceList>(`${BASE}/invoices${query(params)}`),
    placeholderData: (prev) => prev,
  });
}

export function useInvoice(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "invoice", id],
    queryFn: () => http.get<Invoice>(`${BASE}/invoices/${id}`),
    enabled: !!id,
  });
}

export function usePartySummary(partyId: string) {
  return useQuery({
    queryKey: [...KEY, "party-summary", partyId],
    queryFn: () => http.get<PartySummary>(`${BASE}/parties/${partyId}/summary`),
  });
}

export function useCreditTargets(id: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "credit-targets", id],
    queryFn: () => http.get<CreditTarget[]>(`${BASE}/invoices/${id}/credit-targets`),
    enabled,
  });
}

/** Artikel und Varianten für die Zuordnung der Positionen. */
export function useItemSearch(q: string) {
  return useQuery({
    queryKey: [...KEY, "items", q],
    queryFn: () => http.get<ItemHit[]>(`/api/eingangsrechnungen/items${query({ q })}`),
    enabled: q.trim().length > 0,
  });
}

export function useAccountSearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "accounts", q],
    queryFn: () => http.get<AccountHit[]>(`/api/eingangsrechnungen/accounts${query({ q })}`),
    enabled,
  });
}

// Hinweise anderer Module (z. B. Lager) nach Buchen oder Storno: `<Notices scope={NOTICES} />`
export const NOTICES = "eingangsrechnungen";

function noticesOf(data: unknown): string[] {
  if (data && typeof data === "object" && "notices" in data && Array.isArray(data.notices)) return data.notices as string[];
  return [];
}

/** Mutation, die danach alle Abfragen des Moduls (und Karten anderer Module) neu lädt. */
export function useEiMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async (data) => {
      const found = noticesOf(data);
      if (found.length) setNotices(NOTICES, found);
      await client.invalidateQueries({ queryKey: KEY });
      await client.invalidateQueries({ queryKey: ["lager"] });
      await client.invalidateQueries({ queryKey: ["bestellungen"] });
    },
  });
}

// ---------- Dashboard (seit 0.7) ----------

export type DueInvoice = {
  id: string;
  number: string | null;
  supplier: string;
  supplier_number: string | null;
  open_amount: string;
  due_date: string | null;
  /** nur, solange Skonto noch möglich ist */
  skonto_until: string | null;
  skonto_amount: string | null;
  deadline: string | null;
  /** bis zur Frist, negativ = überfällig */
  days_left: number | null;
};

export type DashboardDue = {
  open_count: number;
  open_total: string;
  overdue_count: number;
  overdue_total: string;
  skonto_count: number;
  skonto_total: string;
  credit_count: number;
  credit_total: string;
  items: DueInvoice[];
};

export function useDashboardDue(limit: number, days: number) {
  return useQuery({
    queryKey: [...KEY, "dashboard", limit, days],
    queryFn: () => http.get<DashboardDue>(`/api/eingangsrechnungen/dashboard${query({ limit, days })}`),
  });
}

// ---------- Überweisung vorbereiten (GiroCode, seit 0.56) ----------

/** über FinTS gesendet (Modul Bank, seit 0.88): bei der Bank oder unklar, angenommen */
export type OrderState = "pending" | "accepted" | null;
export type TransferNote = {
  transfer_id: string;
  created_at: string;
  created_by: string | null;
  amount: string;
  order_state?: OrderState;
};
export type TransferItemInput = { invoice_id: string; skonto: boolean };
export type TransferInput = { items: TransferItemInput[]; bank_account_id: string | null };
export type TransferAccount = { id: string; iban: string; bic: string | null; holder: string | null };
export type TransferLine = {
  invoice_id: string;
  number: string | null;
  kind: Kind;
  supplier_number: string | null;
  reference: string;
  open_amount: string;
  skonto_until: string | null;
  skonto_possible: string | null;
  skonto: string;
  amount: string;
  iban: string | null;
  prepared: TransferNote[];
};
export type TransferPreview = {
  party_id: string | null;
  recipient: string;
  iban: string | null;
  bic: string | null;
  amount: string;
  reference: string;
  lines: TransferLine[];
  accounts: TransferAccount[];
  bank_account_id: string | null;
  /** woher die IBAN kommt (seit 0.58) */
  iban_source: "party" | "invoice" | null;
  iban_invoice_id: string | null;
  errors: string[];
  warnings: string[];
};
export type Transfer = {
  id: string;
  party_id: string | null;
  recipient: string;
  iban: string;
  bic: string | null;
  amount: string;
  reference: string;
  created_at: string;
  created_by: string | null;
  invoices: string[];
  /** in einer SEPA-Datei (seit 0.57) */
  sepa_msg_id: string | null;
  execution_date: string | null;
  /** Teil eines Sammelauftrags für FinTS (seit 0.95) */
  batch_id?: string | null;
  order_state?: OrderState;
  /** GiroCode als SVG-Data-URI (Einzelabruf und Anlegen) */
  qr: string | null;
  warnings: string[];
};
export type TransferBatch = { id: string; amount: string; transfers: Transfer[] };
export type OpenTransferItem = {
  id: string;
  number: string | null;
  kind: Kind;
  supplier_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  open_amount: string;
  skonto_until: string | null;
  skonto_possible: string | null;
  overdue: boolean;
  iban: string | null;
  prepared: TransferNote[];
};
export type OpenTransferGroup = {
  party_id: string | null;
  supplier: string;
  has_account: boolean;
  total: string;
  invoices: OpenTransferItem[];
};

/** Was überwiesen würde (ohne Vermerk); lädt bei jeder Änderung der Auswahl neu. */
export function useTransferPreview(input: TransferInput) {
  return useQuery({
    queryKey: [...KEY, "transfer-preview", input],
    queryFn: () => http.post<TransferPreview>(`${BASE}/transfers/preview`, input),
    enabled: input.items.length > 0,
    placeholderData: (prev) => prev,
  });
}

export function useOpenTransfers() {
  return useQuery({
    queryKey: [...KEY, "transfers-open"],
    queryFn: () => http.get<OpenTransferGroup[]>(`${BASE}/transfers/open`),
  });
}

export function useTransfers(limit = 20) {
  return useQuery({
    queryKey: [...KEY, "transfers", limit],
    queryFn: () => http.get<Transfer[]>(`${BASE}/transfers${query({ limit })}`),
  });
}

/** Vorbereitete Überweisung mit GiroCode (erneut anzeigen). */
export function useTransfer(id: string | null) {
  return useQuery({
    queryKey: [...KEY, "transfer", id],
    queryFn: () => http.get<Transfer>(`${BASE}/transfers/${id}`),
    enabled: !!id,
  });
}

/** Sammelauftrag für FinTS (seit 0.95). */
export function useTransferBatch(id: string) {
  return useQuery({
    queryKey: [...KEY, "transfer-batch", id],
    queryFn: () => http.get<TransferBatch>(`${BASE}/transfers/batches/${id}`),
  });
}

/** IBAN in Vierergruppen. */
export function formatIban(iban: string): string {
  return iban.replace(/\s+/g, "").replace(/(.{4})/g, "$1 ").trim();
}
