// Datenzugriff und Hilfen für das Modul Bank (/api/bank).
import { http, query, useMe, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type WriteOffReason = "skonto" | "bad_debt" | "write_off";

export type Account = {
  id: string;
  name: string;
  /** Bankkonto mit IBAN, PayPal-Konto mit E-Mail (seit 0.5) oder Karte (seit 0.44, seit 0.99 auch ohne IBAN) */
  kind: "bank" | "paypal" | "card";
  iban: string | null;
  email: string | null;
  /** alle Buchungen offen einlesen, keine nur als Prüfsumme (seit 0.5) */
  business_only: boolean;
  bic: string | null;
  balance: string | null;
  balance_date: string | null;
  last_import_at: string | null;
  archived: boolean;
  open_count: number;
  /** Abruf über FinTS eingerichtet (seit 0.63) */
  fints?: { blz: string; url: string } | null;
};

export type PrivateEntry = {
  entry_hash: string;
  booking_date: string | null;
  value_date: string | null;
  amount: string;
  currency: string;
  counterparty_name: string;
  counterparty_iban: string;
  counterparty_email: string;
  remittance: string;
  info: string;
  end_to_end: string;
  mandate_id: string;
  signature: string;
  /** schon als privat gespeichert, jetzt als geschäftlich erkannt (seit 0.43) */
  recognized?: boolean;
  /** gleicht einer schon eingelesenen Buchung (seit 0.99) */
  duplicate?: boolean;
};

/** Zuordnung einer Umsatzliste (seit 0.99): Zeile der Überschriften, Spalte → Bedeutung */
export type TableLayout = { header: number; mapping: Record<string, string>; flip: boolean };
export type TableResult = {
  rows: number;
  date_from: string | null;
  date_to: string | null;
  incoming: string;
  outgoing: string;
  pending: number;
  failed: number;
  ignored: number;
  problems: string[];
  more_problems: number;
  /** Beträge gegen die Saldospalte; null ohne Saldospalte */
  balance_check: "ok" | "flipped" | "mismatch" | null;
  sample: { booking_date: string; amount: string; counterparty_name: string; remittance: string }[];
};
export type TablePreview = {
  /** CAMT, PayPal oder C24: ohne Zuordnung einlesen */
  recognized: boolean;
  account_id: string | null;
  layout: TableLayout | null;
  /** Konto nur an den Überschriften erkannt */
  guessed?: boolean;
  remembered: boolean;
  first_lines: string[];
  columns: { index: number; header: string; samples: string[] }[];
  targets: { key: string; label: string; repeat: boolean }[];
  problem: string | null;
  result: TableResult | null;
};
export type TableRequest = { account_id: string | null; layout: TableLayout | null; confirm?: boolean };

function tableForm(file: File, data: TableRequest) {
  const form = new FormData();
  form.append("file", file);
  form.append("data", JSON.stringify(data));
  return form;
}
export const previewTable = (file: File, data: TableRequest) =>
  http.upload<TablePreview>("/api/bank/imports/preview", tableForm(file, data));
export const importTable = (file: File, data: TableRequest) =>
  http.upload<ImportResult>("/api/bank/imports/table", tableForm(file, data));

/** Ohne Rückfrage einlesen: Zuordnung vom letzten Mal, nichts Auffälliges. */
export const isSmooth = (p: TablePreview) =>
  p.remembered && !p.guessed && !!p.account_id && !!p.result && !needsConfirm(p.result) && p.result.rows > 0;
export const needsConfirm = (r: TableResult) =>
  r.problems.length > 0 || r.balance_check === "flipped" || r.balance_check === "mismatch";

export type ImportResult = {
  account_id: string;
  account_name: string;
  entries: number;
  business: number;
  known: number;
  /** davon Ausgänge (seit 0.4) */
  outgoing: number;
  pending: number;
  other: number;
  /** PayPal-Gebühren, gleich kontiert (seit 0.5) */
  fees: number;
  /** privat wegen einer privaten Regel (seit 0.43) */
  private_rule?: number;
  private: PrivateEntry[];
  balance: string | null;
  balance_date: string | null;
  /** FinTS: neu, aber einer früher eingelesenen Buchung gleich, vielleicht doppelt (seit 0.63) */
  similar?: number;
};

export type InvoiceCandidate = {
  id: string;
  number: string | null;
  kind: string;
  party_id: string;
  party_name: string;
  invoice_date: string;
  due_date: string;
  amount_due: string;
  open: string;
  why: "ref" | "partner" | "name" | "search";
  skonto_amount: string | null;
  skonto_until: string | null;
};

/** Offener Beleg der Eingangsrechnungen (seit 0.4): Rechnung zu einem Ausgang, Gutschrift zu einem Eingang. */
export type PurchaseCandidate = {
  id: string;
  number: string | null;
  kind: "invoice" | "credit_note";
  party_id: string | null;
  supplier: string;
  supplier_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  total_gross: string;
  open: string;
  why: "ref" | "partner" | "name" | "supplier" | "receipt" | "search";
  skonto_amount: string | null;
  skonto_until: string | null;
};

/** Buchung auf einem anderen eigenen Konto (Gegenbuchung einer Umbuchung, seit 0.4). */
export type TransferCandidate = {
  id: string;
  account_id: string;
  account_name: string;
  booking_date: string;
  amount: string;
  counterparty_name: string | null;
};

export type PaymentModule = "rechnungen" | "eingangsrechnungen";

export type PaymentCandidate = {
  id: string;
  module: PaymentModule;
  invoice_id: string;
  invoice_number: string | null;
  party_name: string;
  paid_on: string;
  amount: string;
  method: string;
  note: string | null;
};

export type Suggestion = {
  party_id: string | null;
  party_name: string | null;
  by_name: boolean;
  /** Gegenkonto gehört mehreren Kunden (seit 0.2): deren Rechnungen angeboten, keiner vorbelegt. */
  shared_iban: boolean;
  reasons: string[];
  invoices: InvoiceCandidate[];
  preselected: string[];
  skonto: boolean;
  payments: PaymentCandidate[];
  rule_id: string | null;
  rule_pattern: string | null;
  purchases: PurchaseCandidate[];
  purchase_preselected: string[];
  purchase_skonto: boolean;
  /** Konto und Steuersatz aus einer Regel (ohne Beleg) */
  account: string | null;
  account_label: string | null;
  tax_rate: string | null;
  own_account: boolean;
  transfers: TransferCandidate[];
};

export type LinePayment = {
  id: string;
  kind: "created" | "matched";
  module: PaymentModule;
  invoice_id: string | null;
  invoice_number: string | null;
  amount: string | null;
  method: string | null;
};

export type Line = {
  id: string;
  account_id: string;
  account_name: string;
  status: "open" | "done";
  booking_date: string;
  value_date: string | null;
  amount: string;
  currency: string | null;
  counterparty_name: string | null;
  counterparty_iban: string | null;
  counterparty_email: string | null;
  remittance: string | null;
  info: string | null;
  result: "invoice" | "matched" | "other" | "transfer" | null;
  note: string | null;
  account: string | null;
  account_label: string | null;
  tax_rate: string | null;
  transfer: TransferCandidate | null;
  created_at: string;
  done_at: string | null;
  payments: LinePayment[];
  suggestion: Suggestion | null;
};

export type Rule = {
  id: string;
  kind: "iban" | "text" | "email";
  pattern: string;
  classification: "business" | "private";
  party_id: string | null;
  party_name: string | null;
  account: string | null;
  account_label: string | null;
  tax_rate: string | null;
  note: string | null;
  created_at: string;
};

/** Konto aus dem Modul Buchhaltung (seit 0.4). */
export type AccountHit = { number: string; label: string; group: string };

export const REASON_LABEL: Record<string, string> = {
  payment: "erfasste Zahlung mit gleichem Betrag",
  invoice_ref: "Rechnungsnummer im Verwendungszweck",
  iban: "Konto des Kunden",
  iban_shared: "Konto mehrerer Kunden",
  rule_party: "Regel mit Kunde",
  rule_business: "Regel: geschäftlich",
  name: "Name wie ein Kunde",
  purchase_ref: "Rechnungsnummer des Lieferanten im Verwendungszweck",
  supplier_iban: "Konto des Lieferanten",
  supplier_name: "Name wie ein Lieferant",
  receipt: "Kleinbeleg mit gleichem Betrag",
  own_account: "eigenes Konto",
  paypal: "Geld von oder an PayPal",
};

/** Gegenseite einer Buchung: IBAN oder (PayPal) E-Mail. */
export function counterpartyId(line: { counterparty_iban: string | null; counterparty_email?: string | null }) {
  return line.counterparty_iban || line.counterparty_email || null;
}

export const RESULT_LABEL: Record<NonNullable<Line["result"]>, string> = {
  invoice: "Beleg bezahlt",
  matched: "erfasster Zahlung zugeordnet",
  other: "ohne Beleg",
  transfer: "Umbuchung",
};

/** Steuersätze für Buchungen ohne Beleg (im Betrag enthalten). */
export const TAX_RATES = ["19", "7"];

/** Pfad eines Belegs im anderen Modul. */
export function paymentLink(module: PaymentModule, invoiceId: string): string {
  return module === "eingangsrechnungen" ? `/eingangsrechnungen/${invoiceId}` : `/rechnungen/${invoiceId}`;
}

export const WRITE_OFF_LABEL: Record<WriteOffReason, string> = {
  skonto: "Skonto",
  bad_debt: "Forderungsausfall",
  write_off: "Sonstiges",
};

export const METHOD_LABEL: Record<string, string> = {
  transfer: "Überweisung",
  cash: "Bar",
  card: "Karte",
  paypal: "PayPal",
  other: "Sonstige",
  skonto: "Skonto (ausgebucht)",
  bad_debt: "Forderungsausfall (ausgebucht)",
  write_off: "Ausgebucht",
};

const KEY = ["bank"];

export function useAccounts(archived = false) {
  return useQuery({
    queryKey: [...KEY, "accounts", archived],
    queryFn: () => http.get<Account[]>(`/api/bank/accounts${query({ archived: archived || undefined })}`),
  });
}

/** Abruf über die PayPal-API (seit 0.45). */
export type PaypalStatus = {
  enabled: boolean;
  problem: string | null;
  account_id: string | null;
  account_name: string | null;
  /** stündlich im Hintergrund (nur rein geschäftliche Konten) */
  automatic: boolean;
  last_import_at: string | null;
  last_run_at: string | null;
  error: string | null;
};

export function usePaypalStatus(enabled = true) {
  return useQuery({
    queryKey: [...KEY, "paypal"],
    queryFn: () => http.get<PaypalStatus>("/api/bank/paypal"),
    enabled,
  });
}

/** Bankkonten mit FinTS-Zugang (seit 0.63). */
export type FintsStatus = { ready: boolean; accounts: { id: string; name: string; since: string }[] };

/** Rückfrage der Bank (mit `session` fortsetzen) oder Ergebnis des Abrufs. */
export type FintsStep = {
  session: string | null;
  ask: "method" | "medium" | "approve" | "tan" | null;
  text: string;
  options: { id: string; label: string }[];
  image: string | null;
  waiting: boolean;
  result: ImportResult | null;
};

export function useFintsStatus() {
  return useQuery({
    queryKey: [...KEY, "fints"],
    queryFn: () => http.get<FintsStatus>("/api/bank/fints"),
  });
}

export type LineFilter = { direction?: "in" | "out"; unassigned?: boolean };

/** Seitengröße der Buchungslisten (seit 0.8 mit Seitenblättern). */
export const LINES_PAGE = 50;

export function useLines(status: "open" | "done", q = "", filter: LineFilter = {}, offset = 0) {
  return useQuery({
    queryKey: [...KEY, "lines", status, q, filter, offset],
    queryFn: () =>
      http.get<{ items: Line[]; total: number }>(
        `/api/bank/lines${query({
          status,
          q: q || undefined,
          limit: LINES_PAGE,
          offset: offset || undefined,
          direction: filter.direction,
          unassigned: filter.unassigned || undefined,
        })}`,
      ),
    placeholderData: (previous) => previous,
  });
}

/** Optionale Module im Mandanten aktiv? (Eingangsrechnungen, Konten; seit 0.4) */
export function useOptional() {
  const modules = useMe().data?.modules ?? [];
  return { purchases: modules.includes("eingangsrechnungen"), konten: modules.includes("buchhaltung") };
}

export function usePurchaseSearch(q: string, kind: PurchaseCandidate["kind"], enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "purchases", kind, q],
    queryFn: () => http.get<PurchaseCandidate[]>(`/api/bank/purchases${query({ q, kind })}`),
    enabled,
  });
}

export function useLedgerAccounts(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "ledger-accounts", q],
    queryFn: () => http.get<AccountHit[]>(`/api/bank/ledger-accounts${query({ q })}`),
    enabled,
  });
}

export function useRules() {
  return useQuery({ queryKey: [...KEY, "rules"], queryFn: () => http.get<Rule[]>("/api/bank/rules") });
}

export function useInvoiceSearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "invoices", q],
    queryFn: () => http.get<InvoiceCandidate[]>(`/api/bank/invoices${query({ q })}`),
    enabled,
  });
}

/** Ändert Bankdaten und Zahlungen: Bank und Rechnungen neu laden. */
export type RulesMigrated = { moved: number; failed: [string, string][] };

/** IBAN-Regeln mit Kunde, die in den Kundenstamm übernommen werden können (seit 0.2). */
export function migratableRules(rules: Rule[]): Rule[] {
  return rules.filter((r) => r.kind === "iban" && r.classification === "business" && r.party_id);
}

export function useBankMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: KEY });
      await client.invalidateQueries({ queryKey: ["rechnungen"] });
      await client.invalidateQueries({ queryKey: ["eingangsrechnungen"] });
    },
  });
}

// ---------- Verteilen ----------

function cents(value: string): number {
  return Math.round(Number(value) * 100);
}

function amount(c: number): string {
  return (c / 100).toFixed(2);
}

export type Allocation = { invoice_id: string; amount: string; rest: string };

/**
 * Betrag der Buchung der Reihe nach auf die ausgewählten Rechnungen verteilen: jede bekommt ihren
 * offenen Betrag, die letzte den Rest (weniger = Rest bleibt offen oder wird ausgebucht, mehr =
 * Überzahlung). `error`, wenn eine Rechnung nichts mehr bekäme.
 */
export function distribute(total: string, invoices: { id: string; open: string }[]): { allocations: Allocation[]; error: string | null } {
  let left = cents(total);
  const allocations: Allocation[] = [];
  for (const [i, inv] of invoices.entries()) {
    const open = cents(inv.open);
    const last = i === invoices.length - 1;
    const take = last ? left : Math.min(open, left);
    if (take <= 0) {
      return { allocations, error: "Der Betrag reicht nicht für alle ausgewählten Rechnungen." };
    }
    allocations.push({ invoice_id: inv.id, amount: amount(take), rest: amount(open - take) });
    left -= take;
  }
  return { allocations, error: null };
}

/** Summe der Beträge (für die Zuordnung erfasster Zahlungen). */
export function sumOf(values: string[]): string {
  return amount(values.reduce((s, v) => s + cents(v), 0));
}

// ---------- Wege einer offenen Buchung (seit 0.4) ----------

export type Mode = "invoices" | "purchases" | "payments" | "other" | "transfer";

/** Betrag ohne Vorzeichen (Ausgänge sind negativ). */
export function absAmount(value: string): string {
  return value.startsWith("-") ? value.slice(1) : value;
}

/**
 * Wege, die eine Buchung anbietet: Eingänge bezahlen Rechnungen und erstatten Gutschriften der
 * Eingangsrechnungen, Ausgänge bezahlen Eingangsrechnungen; dazu erfasste Zahlungen, ohne Beleg und
 * Umbuchung (nur mit Gegenbuchung).
 */
export function modesFor(line: Line, opt: { purchases: boolean }): Mode[] {
  const incoming = !line.amount.startsWith("-");
  const modes: Mode[] = [];
  if (incoming) modes.push("invoices");
  if (opt.purchases) modes.push("purchases");
  modes.push("payments", "other");
  if (line.suggestion?.transfers.length) modes.push("transfer");
  return modes;
}

/** Vorauswahl: was der Vorschlag am sichersten trifft. */
export function initialMode(line: Line, opt: { purchases: boolean }): Mode {
  const s = line.suggestion;
  const modes = modesFor(line, opt);
  const incoming = !line.amount.startsWith("-");
  if (!s) return modes[0];
  if (incoming && s.preselected.length) return "invoices";
  if (opt.purchases && s.purchase_preselected.length) return "purchases";
  if (s.payments.length) return "payments";
  if (s.transfers.length) return "transfer";
  if (s.account) return "other";
  if (incoming && s.invoices.length) return "invoices";
  if (opt.purchases && s.purchases.length) return "purchases";
  return incoming ? "invoices" : opt.purchases ? "purchases" : "other";
}

// ---------- Dashboard (seit 0.6) ----------

export type StaleAccount = { id: string; name: string; last_import_at: string | null; days: number | null };

export type DashboardLines = {
  open_count: number;
  /** `null`, wenn das Modul Buchhaltung nicht aktiv ist */
  unassigned_count: number | null;
  stale: StaleAccount[];
  items: Line[];
};

export function useDashboardLines(limit: number, onlyOpen: boolean) {
  return useQuery({
    queryKey: [...KEY, "dashboard", limit, onlyOpen],
    queryFn: () =>
      http.get<DashboardLines>(`/api/bank/dashboard${query({ limit, only_open: onlyOpen || undefined })}`),
  });
}

/** Kurztext, was mit einer Buchung geschah: offen, Rechnungsnummern, Konto, Umbuchung. */
export function lineState(line: Line): string {
  if (line.status === "open") return "offen";
  const numbers = [...new Set(line.payments.map((p) => p.invoice_number).filter(Boolean))];
  if ((line.result === "invoice" || line.result === "matched") && numbers.length) return numbers.join(", ");
  if (line.result === "other" && line.account) return `Konto ${line.account}`;
  return line.result ? RESULT_LABEL[line.result] : "";
}

// ---------- Überweisen über FinTS (seit 0.88) ----------

export type PayeeCheck = { result: "match" | "close" | "none" | "unknown"; name: string | null };
export type TransferOrder = {
  id: string;
  status: "check" | "sending" | "unclear" | "accepted" | "rejected";
  recipient: string;
  amount: string;
  account_name: string;
  payee: PayeeCheck | null;
  message: string | null;
  created_at: string;
  created_by: string | null;
  resolved: boolean;
  transfer_id: string;
};
/** Sammelauftrag (seit 0.95) */
export type BatchItem = {
  id: string;
  recipient: string;
  iban: string;
  amount: string;
  reference: string;
  problem: string | null;
  order: TransferOrder | null;
};
export type BatchView = {
  ready: boolean;
  accounts: { id: string; name: string; iban: string }[];
  limit: string;
  items: BatchItem[];
};
export type TransferView = {
  ready: boolean;
  accounts: { id: string; name: string; iban: string }[];
  limit: string;
  recipient: string;
  iban: string;
  amount: string;
  reference: string;
  problem: string | null;
  order: TransferOrder | null;
};
export type TransferStep = Omit<FintsStep, "ask" | "result"> & {
  ask: "method" | "medium" | "approve" | "tan" | "payee" | null;
  payee: PayeeCheck | null;
  order: TransferOrder | null;
  /** alle Überweisungen eines Sammelauftrags */
  orders: TransferOrder[];
};
