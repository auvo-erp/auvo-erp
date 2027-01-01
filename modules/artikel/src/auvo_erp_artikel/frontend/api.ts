// Datenzugriff und Hilfen für das Modul Artikel (/api/artikel).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type ItemKind = "product" | "service";
export type SurchargeKind = "amount" | "percent";

// Einheiten nach UN/ECE Recommendation 20 (wie im Backend, models.UNITS)
export const UNITS: Record<string, string> = {
  C62: "Stück",
  SET: "Set",
  PR: "Paar",
  HUR: "Stunde",
  DAY: "Tag",
  MTR: "Meter",
  MTK: "Quadratmeter",
  KGM: "Kilogramm",
  LTR: "Liter",
  LS: "Pauschale",
};
export const KIND_LABEL: Record<ItemKind, string> = { product: "Produkt", service: "Leistung" };
export const TAX_RATES = [19, 7, 0] as const;

export type Category = { id: string; kind: ItemKind; name: string; archived_at: string | null };
/** Hersteller (seit 0.55), Liste wie die Warengruppen */
export type Manufacturer = { id: string; name: string; archived_at: string | null };
export type AttributeValue = {
  id: string;
  attribute_id: string;
  label: string;
  code: string;
  position: number;
  archived_at: string | null;
};
export type Attribute = {
  id: string;
  kind: ItemKind;
  name: string;
  position: number;
  archived_at: string | null;
  values: AttributeValue[];
};

export type Tier = { min_qty: string; price_gross: string };
export type Option = { value_id: string; surcharge_kind: SurchargeKind; surcharge: string };
export type ItemImage = { id: string; filename: string; content_type: string; position: number };
export type Variant = {
  id: string;
  number: string;
  variant_label: string | null;
  variant_value_ids: string[];
  price_gross: string;
  price_manual: boolean;
  ean: string | null;
  archived_at: string | null;
};

export type Item = {
  id: string;
  number: string;
  kind: ItemKind;
  name: string;
  description: string | null;
  unit: string;
  tax_rate: string;
  price_gross: string;
  purchase_price_net: string | null;
  /** Datum des Einkaufspreises (Beleg oder Tag der Eingabe) */
  purchase_price_date: string | null;
  /** Einkaufskonto (Modul Buchhaltung) */
  purchase_account: string | null;
  is_raw_material: boolean;
  is_finished_product: boolean;
  can_order: boolean;
  can_produce: boolean;
  can_sell: boolean;
  can_process: boolean;
  category_id: string | null;
  ean: string | null;
  notes: string | null;
  /** Herstellerangaben (seit 0.55); Varianten übernehmen sie vom Grundartikel */
  manufacturer_id: string | null;
  /** unverbindliche Preisempfehlung des Herstellers, brutto */
  msrp_gross: string | null;
  material: string | null;
  print_details: string | null;
  custom: Record<string, unknown>;
  dolibarr_id: number | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
  parent_id: string | null;
  parent_number: string | null;
  variant_label: string | null;
  variant_value_ids: string[] | null;
  price_manual: boolean;
  tiers: Tier[];
  options: Option[];
  images: ItemImage[];
  variants: Variant[];
};

export type ItemListItem = {
  id: string;
  number: string;
  kind: ItemKind;
  name: string;
  unit: string;
  tax_rate: string;
  price_gross: string;
  category_id: string | null;
  parent_id: string | null;
  variant_label: string | null;
  variant_count: number;
  image_id: string | null;
  archived_at: string | null;
};
export type ItemList = { items: ItemListItem[]; total: number; limit: number; offset: number };

export type ItemInput = Partial<{
  number: string | null;
  kind: ItemKind;
  name: string;
  description: string | null;
  unit: string;
  tax_rate: number;
  price_gross: string;
  price_manual: boolean;
  purchase_price_net: string | null;
  purchase_account: string | null;
  is_raw_material: boolean;
  is_finished_product: boolean;
  can_order: boolean;
  can_produce: boolean;
  can_sell: boolean;
  can_process: boolean;
  category_id: string | null;
  ean: string | null;
  notes: string | null;
  manufacturer_id: string | null;
  msrp_gross: string | null;
  material: string | null;
  print_details: string | null;
  archived: boolean;
  custom: Record<string, unknown>;
}>;

// ---------- Zahlen ----------

/** Betrag aus der API ("19.9900") deutsch, mindestens zwei, höchstens vier Nachkommastellen. */
export function formatMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "–";
  return `${Number(value).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 4 })} €`;
}

/** Menge oder Prozent deutsch ohne überflüssige Nullen ("10.000" → "10"). */
export function formatNumber(value: string | number): string {
  return Number(value).toLocaleString("de-DE", { maximumFractionDigits: 4 });
}

/** Wert aus der API für ein Eingabefeld: "19.9900" → "19,99", "10.000" → "10". */
export function toInput(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const [int, frac = ""] = value.split(".");
  const trimmed = frac.replace(/0+$/, "");
  const decimals = trimmed.length > 0 && trimmed.length < 2 && value.includes(".") ? trimmed.padEnd(2, "0") : trimmed;
  return decimals ? `${int},${decimals}` : int;
}

/**
 * Eingabe für die API: "1.234,5" → "1234.5". Leer → null. Ungültig → die Eingabe unverändert,
 * dann meldet die API den Fehler am Feld.
 */
export function fromInput(value: string): string | null {
  const t = value.trim().replace(/\s|€|%/g, "");
  if (!t) return null;
  const normalized = t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t;
  return /^-?\d+(\.\d+)?$/.test(normalized) ? normalized : t;
}

/** Artikel bei einem Lieferanten: dessen Artikelnummer und zuletzt gezahlter Nettopreis. */
export type SupplierItem = {
  id: string;
  party_id: string;
  party_number: string;
  party_name: string;
  supplier_number: string | null;
  last_price_net: string | null;
  last_price_date: string | null;
};

export type SupplierHit = { id: string; number: string; display_name: string; city: string | null };

// ---------- Abfragen ----------

const KEY = ["artikel"] as const;

export type ItemFilter = {
  q?: string;
  kind?: ItemKind;
  category_id?: string;
  archived?: boolean;
  sort?: string;
  limit?: number;
  offset?: number;
};

export function useItems(filter: ItemFilter) {
  return useQuery({
    queryKey: [...KEY, "items", filter],
    queryFn: () => http.get<ItemList>(`/api/artikel/items${query(filter)}`),
    placeholderData: (previous) => previous,
  });
}

export function useItem(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "item", id],
    queryFn: () => http.get<Item>(`/api/artikel/items/${id}`),
    enabled: !!id,
  });
}

export function useSupplierItems(itemId: string, enabled = true) {
  return useQuery({
    enabled: enabled && itemId !== "",
    queryKey: [...KEY, "suppliers", itemId],
    queryFn: () => http.get<SupplierItem[]>(`/api/artikel/items/${itemId}/suppliers`),
  });
}

/** Lieferanten aus dem Kundenstamm (Rolle Lieferant). */
export function useSupplierSearch(q: string) {
  return useQuery({
    queryKey: [...KEY, "supplier-search", q],
    queryFn: () =>
      http.get<{ items: SupplierHit[] }>(`/api/parties${query({ q, role: "supplier", limit: 10 })}`).then((r) => r.items),
    enabled: q.trim().length > 0,
  });
}

/** Warengruppen (`product`) bzw. Dienstleistungsgruppen (`service`, seit 0.9). */
export function useCategories(kind: ItemKind, archived = false) {
  return useQuery({
    queryKey: [...KEY, "categories", kind, archived],
    queryFn: () => http.get<Category[]>(`/api/artikel/categories${query({ kind, archived: archived || undefined })}`),
  });
}

/** Hersteller (seit 0.55); mit `archived` auch archivierte. */
export function useManufacturers(archived = false) {
  return useQuery({
    queryKey: [...KEY, "manufacturers", archived],
    queryFn: () => http.get<Manufacturer[]>(`/api/artikel/manufacturers${query({ archived: archived || undefined })}`),
  });
}

/** Merkmale für Produkte bzw. Leistungen (seit 0.9). */
export function useAttributes(kind: ItemKind, archived = false) {
  return useQuery({
    queryKey: [...KEY, "attributes", kind, archived],
    queryFn: () => http.get<Attribute[]>(`/api/artikel/attributes${query({ kind, archived: archived || undefined })}`),
  });
}

/** Bezeichnungen je Art für Gruppen und Merkmale. */
export const GROUP_LABEL: Record<ItemKind, { one: string; many: string; example: string }> = {
  product: { one: "Warengruppe", many: "Warengruppen", example: "z. B. Zubehör" },
  service: { one: "Dienstleistungsgruppe", many: "Dienstleistungsgruppen", example: "z. B. Montage" },
};

/** Mutation, die danach alle Artikel-Abfragen neu lädt. */
export function useArtikelMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => client.invalidateQueries({ queryKey: KEY }),
  });
}

/** Bild als Objekt-URL (die API liefert es als Download, ohne Bildtyp). */
export function useImageUrl(imageId: string | null | undefined, contentType = "image/png") {
  return useQuery({
    queryKey: [...KEY, "image", imageId],
    queryFn: async () => {
      const blob = await http.blob(`/api/artikel/images/${imageId}`);
      return URL.createObjectURL(new Blob([blob], { type: blob.type && blob.type !== "application/octet-stream" ? blob.type : contentType }));
    },
    enabled: !!imageId,
    staleTime: Infinity,
  });
}

// ---------- Einkaufskonto (Modul Buchhaltung) ----------

export type AccountHit = { number: string; label: string; group: string | null; hidden: boolean };
export const ACCOUNT_GROUPS: [string, string][] = [
  ["expense", "Betriebsausgaben"],
  ["neutral", "Nicht gewinnwirksam"],
  ["income", "Betriebseinnahmen"],
  ["private", "Entnahmen und Einlagen"],
];

/** Konten zur Auswahl (leer ohne das Modul Buchhaltung). */
export function useAccounts(enabled: boolean) {
  return useQuery({
    queryKey: ["artikel", "accounts"],
    queryFn: () => http.get<AccountHit[]>("/api/artikel/accounts"),
    enabled,
    staleTime: 60_000,
  });
}
