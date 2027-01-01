// Datenzugriff und Hilfen für das Modul Aufträge (/api/auftraege).
import { useSyncExternalStore } from "react";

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

export type Status = "draft" | "confirmed" | "in_progress" | "done" | "cancelled";
export type TextKind = "intro" | "closing" | "line";
export type DocumentKind = "confirmation" | "delivery_note";

export const STATUS_LABEL: Record<Status, string> = {
  draft: "Entwurf",
  confirmed: "Bestätigt",
  in_progress: "In Arbeit",
  done: "Erledigt",
  cancelled: "Storniert",
};
export const TEXT_KIND_LABEL: Record<TextKind, string> = {
  intro: "Einleitung",
  closing: "Schlusstext",
  line: "Position",
};
export const DOCUMENT_LABEL: Record<DocumentKind, string> = {
  confirmation: "Auftragsbestätigung",
  delivery_note: "Lieferschein",
};
export const DOCUMENT_FILE: Record<DocumentKind, string> = {
  confirmation: "Auftragsbestaetigung",
  delivery_note: "Lieferschein",
};
export type VatGroup = { rate: string; net: string; vat: string; gross: string };

export type OrderDocument = {
  id: string;
  kind: DocumentKind;
  revision: number;
  created_at: string;
  sent_at: string | null;
  /** Lieferscheine ab 0.84: eigene Nummer, Datum, Mengen */
  number: string | null;
  delivery_date: string | null;
  cancelled_at: string | null;
  lines: { name: string | null; quantity: string; unit: string | null }[];
};

/** legacy: Lieferschein von vor 0.84, steht für den ganzen Auftrag */
export type DeliveryState = "none" | "partial" | "full" | "legacy";
/** Offener Rest beim Abschluss: gilt als geliefert oder entfällt */
export type Rest = "delivered" | "dropped";
/** Position mit der gelieferten Menge laut Lieferscheinen und der berechneten laut Teilrechnungen (seit 0.100) */
export type OrderLine = DocumentLine & { delivered: string; invoiced?: string };

export type Order = {
  id: string;
  number: string | null;
  status: Status;
  party_id: string;
  party_name: string;
  contact_id: string | null;
  delivery_address: string | null;
  order_date: string;
  delivery_date: string | null;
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
  small_business: boolean;
  /** ohne Umsatzsteuer (seit 0.96), bei „exempt“ mit Grund */
  tax_case: TaxCase | null;
  tax_reason: string | null;
  notes: string | null;
  /** Ordner auf dem Netzlaufwerk (seit 0.83) */
  folder: string | null;
  custom: Record<string, unknown>;
  quote_id: string | null;
  quote_number: string | null;
  invoiced_at: string | null;
  /** Teilrechnungen, Rest noch offen (seit 0.100) */
  partly_invoiced?: boolean;
  confirmed_at: string | null;
  done_at: string | null;
  cancelled_at: string | null;
  sent_at: string | null;
  created_at: string;
  updated_at: string;
  lines: OrderLine[];
  documents: OrderDocument[];
  changed_since_confirmation: boolean;
  delivery_state: DeliveryState;
  rest: Rest | null;
  /** Freigabe, neueste Fassung (seit 0.85) */
  approval?: Exclude<ApprovalStatus, "withdrawn"> | null;
  /** Hinweise anderer Module zur eben ausgeführten Aktion (z. B. Lager: Bestand negativ) */
  warnings?: string[];
};

export type OrderListItem = {
  id: string;
  number: string | null;
  status: Status;
  party_id: string;
  party_name: string;
  order_date: string;
  delivery_date: string | null;
  customer_reference: string | null;
  subject: string | null;
  total_gross: string;
  invoiced_at: string | null;
  /** Teilrechnungen, Rest noch offen (seit 0.100) */
  partly_invoiced?: boolean;
};
export type OrderList = { items: OrderListItem[]; total: number; limit: number; offset: number };

export type OrderInput = Partial<{
  party_id: string;
  contact_id: string | null;
  delivery_address: string | null;
  order_date: string;
  delivery_date: string | null;
  customer_reference: string | null;
  subject: string | null;
  intro: string | null;
  closing: string | null;
  discount_percent: string;
  tax_case?: TaxCase | null;
  tax_reason?: string | null;
  notes: string | null;
  /** Ordner auf dem Netzlaufwerk (seit 0.83) */
  folder: string | null;
  custom: Record<string, unknown>;
  /** `id`: vorhandene Position ändern; nötig, sobald etwas geliefert ist */
  lines: (LineInput & { id?: string })[];
}>;

export type QuoteHit = {
  id: string;
  number: string | null;
  status: string;
  quote_date: string;
  subject: string | null;
  total_gross: string;
  order_id: string | null;
};
export type TextBlock = { id: string; name: string; kind: TextKind; text: string; archived_at: string | null };
export type Settings = { small_business: boolean };

// Aus dem Kern (/api/parties), nur die benötigten Felder
export type PartyContact = {
  id: string;
  first_name: string | null;
  last_name: string;
  email: string | null;
  is_primary: boolean;
};
export type PartyAddress = {
  id: string;
  kind: string;
  street: string;
  street2: string | null;
  postal_code: string;
  city: string;
  country: string;
  is_default: boolean;
};
export type PartyDetail = {
  vat_id?: string | null;
  /** schuldet die Umsatzsteuer selbst (§ 13b UStG, seit 0.96) */
  reverse_charge?: boolean;
  id: string;
  display_name: string;
  email: string | null;
  contacts: PartyContact[];
  addresses: PartyAddress[];
};

// ---------- Abfragen ----------

const KEY = ["auftraege"] as const;

export type OrderFilter = {
  q?: string;
  status?: string;
  party_id?: string;
  delivery_from?: string;
  delivery_to?: string;
  sort?: string;
  limit?: number;
  offset?: number;
};

/** Zusammenfassung eines Kunden für die Kundenakte (seit 0.2). */
export type PartyOrderSummary = {
  active_count: number;
  active_net: string;
  late_count: number;
  uninvoiced_count: number;
  uninvoiced_net: string;
};

export function usePartyOrderSummary(partyId: string) {
  return useQuery({
    queryKey: [...KEY, "party-summary", partyId],
    queryFn: () => http.get<PartyOrderSummary>(`/api/auftraege/parties/${partyId}/summary`),
  });
}

/** Heutiges Datum als JJJJ-MM-TT (Ortszeit). */
export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Liefertermin überschritten: bestätigt oder in Arbeit, Termin vor heute (Datum als JJJJ-MM-TT). */
export function isLate(o: Pick<OrderListItem, "status" | "delivery_date">, today: string): boolean {
  return (o.status === "confirmed" || o.status === "in_progress") && !!o.delivery_date && o.delivery_date < today;
}

export function useOrders(filter: OrderFilter) {
  return useQuery({
    queryKey: [...KEY, "orders", filter],
    queryFn: () => http.get<OrderList>(`/api/auftraege/orders${query(filter)}`),
    placeholderData: (previous) => previous,
  });
}

export function useOrder(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "order", id],
    queryFn: () => http.get<Order>(`/api/auftraege/orders/${id}`),
    enabled: !!id,
  });
}

export function useQuotesOfParty(partyId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "quotes", partyId],
    queryFn: () => http.get<QuoteHit[]>(`/api/auftraege/quotes${query({ party_id: partyId ?? "" })}`),
    enabled: enabled && !!partyId,
  });
}

export function useTexts(archived = false) {
  return useQuery({
    queryKey: [...KEY, "texts", archived],
    queryFn: () => http.get<TextBlock[]>(`/api/auftraege/texts${query({ archived: archived || undefined })}`),
  });
}

export function useSettings() {
  return useQuery({ queryKey: [...KEY, "settings"], queryFn: () => http.get<Settings>("/api/auftraege/settings") });
}

/** Artikelsuche für den Positionseditor (Artikel und Varianten aus dem Modul Artikel). */
export const ITEM_SEARCH: ItemSearch = {
  key: "auftraege",
  fn: (q) => http.get<LineItemHit[]>(`/api/auftraege/items${query({ q, limit: 10 })}`),
};

export function useParty(id: string | null | undefined) {
  return useQuery({
    queryKey: [...KEY, "party", id],
    queryFn: () => http.get<PartyDetail>(`/api/parties/${id}`),
    enabled: !!id,
  });
}

/** Mutation, die danach alle Auftrags-Abfragen neu lädt (auch Angebote: Status „Angenommen“). */
// Hinweise anderer Module (Antwort `warnings`), bis sie weggeklickt werden
let hookWarnings: string[] = [];
const listeners = new Set<() => void>();

export function setHookWarnings(next: string[]) {
  hookWarnings = next;
  for (const l of listeners) l();
}

export function useHookWarnings(): string[] {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => hookWarnings,
  );
}

function warningsOf(data: unknown): string[] {
  if (data && typeof data === "object" && "warnings" in data && Array.isArray(data.warnings)) return data.warnings as string[];
  return [];
}

export function useAuftraegeMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async (data) => {
      const found = warningsOf(data);
      if (found.length) setHookWarnings(found);
      await client.invalidateQueries({ queryKey: KEY });
      await client.invalidateQueries({ queryKey: ["angebote"] });
      // Belegfluss und die Karte „Lager“ hängen an Lieferscheinen und Status
      void client.invalidateQueries({ queryKey: ["flow"] });
      void client.invalidateQueries({ queryKey: ["lager"] });
    },
  });
}

/** Anschrift als Text für das Feld „Lieferanschrift“. */
export function addressText(a: PartyAddress): string {
  return [a.street, a.street2, `${a.postal_code} ${a.city}`.trim(), a.country && a.country !== "DE" ? a.country : null]
    .filter(Boolean)
    .join("\n");
}

/** Dateiname eines aufbewahrten Belegs (wie im Backend). */
export function documentFilename(doc: OrderDocument, number: string | null): string {
  if (doc.number) return `${DOCUMENT_FILE[doc.kind]}_${doc.number}.pdf`;
  return `${DOCUMENT_FILE[doc.kind]}_${number ?? "Entwurf"}${doc.revision > 1 ? `_${doc.revision}` : ""}.pdf`;
}

/** Widget „Aufträge“ (seit 0.4): Summen über alle Kunden und die gewählte Liste. */
export type DashboardList = "uninvoiced" | "delivery";
export type DashboardOrders = PartyOrderSummary & {
  list: DashboardList;
  items: {
    id: string;
    number: string | null;
    status: Status;
    party_id: string;
    party_name: string;
    subject: string | null;
    total_net: string;
    delivery_date: string | null;
    /** Tage bis zum Liefertermin; negativ = verspätet */
    days_to_delivery: number | null;
    done_on: string | null;
  }[];
};

export function useDashboardOrders(limit: number, list: DashboardList) {
  return useQuery({
    queryKey: [...KEY, "dashboard", limit, list],
    queryFn: () => http.get<DashboardOrders>(`/api/auftraege/dashboard${query({ limit, list })}`),
  });
}

// ---------- Dateien (seit 0.83) ----------

export type FileKind = "print" | "approval" | "photo" | "other";
export const FILE_KINDS: [FileKind, string][] = [
  ["print", "Vorlage"],
  ["approval", "Freigabe"],
  ["photo", "Foto"],
  ["other", "Sonstiges"],
];
/** Grenze je Datei, wie im Backend */
export const MAX_FILE_MB = 25;

export type OrderFile = {
  id: string;
  kind: FileKind;
  filename: string;
  content_type: string;
  size: number;
  note: string | null;
  created_at: string;
};

export function useOrderFiles(orderId: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "files", orderId],
    queryFn: () => http.get<OrderFile[]>(`/api/auftraege/orders/${orderId}/files`),
    enabled: !!orderId,
  });
}

export function uploadOrderFile(orderId: string, file: File, kind: FileKind) {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return http.upload<OrderFile>(`/api/auftraege/orders/${orderId}/files`, form);
}

/** Freigabe (seit 0.85); überholt ist jede Fassung außer der neuesten. */
export type ApprovalStatus = "waiting" | "approved" | "changes" | "withdrawn";
export type Approval = {
  id: string;
  version: number;
  status: ApprovalStatus;
  message: string | null;
  sent_to: string | null;
  created_at: string;
  opened_at: string | null;
  answered_at: string | null;
  answered_name: string | null;
  comment: string | null;
  via_portal: boolean;
  /** order_file_id ist leer, wenn die Datei gelöscht wurde */
  files: { order_file_id: string | null; filename: string; sha256: string }[];
};
/** label: Bezeichnung aus den Einstellungen; portal: Kundenportal eingerichtet, Versand möglich */
export type Approvals = { label: string; portal: boolean; items: Approval[] };

export function useApprovals(orderId: string) {
  return useQuery({
    queryKey: [...KEY, "approvals", orderId],
    queryFn: () => http.get<Approvals>(`/api/auftraege/orders/${orderId}/approvals`),
  });
}

/** Größe zum Lesen, z. B. „3,4 MB“. */
export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;
}

/** Anhänge einer Mail im Posteingang und die Aufträge ihres Kunden. */
export type MailFiles = {
  files: { attachment_id: string; filename: string; size: number; order_ids: string[] }[];
  orders: { id: string; number: string | null; subject: string | null; order_date: string }[];
};

export function useMailFiles(messageId: string) {
  return useQuery({
    queryKey: [...KEY, "inbox", messageId],
    queryFn: () => http.get<MailFiles>(`/api/auftraege/inbox/${messageId}`),
  });
}

// ---------- Lieferungen (seit 0.84) ----------

/** Noch zu liefern; negativ bei Rücknahmen, 0 bei Texten und Überschriften. */
export function openQuantity(line: Pick<OrderLine, "kind" | "quantity" | "delivered">): number {
  if (line.kind !== "item" && line.kind !== "free") return 0;
  // drei Nachkommastellen wie in der Datenbank, ohne Rundungsreste
  return Math.round((Number(line.quantity) - Number(line.delivered)) * 1000) / 1000;
}

// ---------- Versand (seit 0.89) ----------

export type ShippingMethod = {
  id: string;
  name: string;
  carrier: string | null;
  dimensions: string | null;
  max_weight: string | null;
  price: string | null;
  /** Haftung in €; "0.00" = keine, null = unbekannt */
  liability: string | null;
  tracking_url: string | null;
  pickup: boolean;
  /** Versandart von Sendcloud (seit 0.90): Das Label lässt sich kaufen */
  option_code: string | null;
  contract_id: number | null;
  archived_at: string | null;
};
export type Shipment = {
  id: string;
  document_id: string;
  document_number: string | null;
  document_cancelled: boolean;
  method_id: string;
  method_name: string;
  carrier: string | null;
  pickup: boolean;
  shipped_on: string;
  tracking_number: string | null;
  tracking_url: string | null;
  weight: string | null;
  cost: string | null;
  note: string | null;
  has_label: boolean;
  /** Label über Sendcloud; null = selbst gekauft, pending = Kauf ohne Antwort */
  label_state: "pending" | "bought" | "cancelling" | "cancelled" | null;
  sent_at: string | null;
};
export type Recipient = {
  name: string;
  contact: string | null;
  street: string;
  extra: string | null;
  postal_code: string;
  city: string;
  email: string | null;
  phone: string | null;
};
export type OrderShipments = { address: string[]; recipient: Recipient | null; sendcloud: boolean; items: Shipment[] };

// Labels über Sendcloud (seit 0.90)
export type SendcloudAccount = { connected: boolean; public_key: string | null };
export type SendcloudOption = {
  code: string;
  name: string;
  carrier: string;
  contract_id: number | null;
  contract_name: string | null;
  max_weight: string | null;
  dimensions: string | null;
  test: boolean;
  added: boolean;
};
export type LabelNeed = "to_email" | "to_telephone" | "length" | "width" | "height";
export type LabelQuote = {
  purchase_id: string;
  price: string | null;
  price_gross: string | null;
  surcharges: string;
  needs: LabelNeed[];
};

export function useSendcloudAccount() {
  return useQuery({
    queryKey: [...KEY, "sendcloud"],
    queryFn: () => http.get<SendcloudAccount>("/api/auftraege/sendcloud/account"),
  });
}

export function useSendcloudOptions(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "sendcloud", "options"],
    queryFn: () => http.get<SendcloudOption[]>("/api/auftraege/sendcloud/options"),
    enabled,
    retry: false,
  });
}
export type ShipmentHit = Shipment & { order_id: string; order_number: string | null; party_name: string };
export type ShipmentList = { items: ShipmentHit[]; total: number; months: { month: string; count: number; cost: string }[] };

export function useShippingMethods(archived = false) {
  return useQuery({
    queryKey: [...KEY, "shipping-methods", archived],
    queryFn: () => http.get<ShippingMethod[]>(`/api/auftraege/shipping-methods${query({ archived })}`),
  });
}

export function useOrderShipments(orderId: string) {
  return useQuery({
    queryKey: [...KEY, "shipments", orderId],
    queryFn: () => http.get<OrderShipments>(`/api/auftraege/orders/${orderId}/shipments`),
  });
}

export function useShipments(params: { q?: string; limit: number; offset: number }) {
  return useQuery({
    queryKey: [...KEY, "shipment-list", params],
    queryFn: () => http.get<ShipmentList>(`/api/auftraege/shipments${query(params)}`),
    placeholderData: (previous) => previous,
  });
}

/** Maße, Höchstgewicht und Haftung einer Versandart in einer Zeile. */
export function methodHint(m: ShippingMethod): string {
  const parts = [
    m.dimensions && `bis ${m.dimensions}`,
    m.max_weight && `bis ${Number(m.max_weight).toLocaleString("de-DE")} kg`,
    m.liability && (Number(m.liability) === 0 ? "ohne Haftung" : `Haftung bis ${Number(m.liability).toLocaleString("de-DE")} €`),
    !m.pickup && !m.tracking_url && "ohne Sendungsverfolgung",
  ];
  return parts.filter(Boolean).join(" · ");
}
