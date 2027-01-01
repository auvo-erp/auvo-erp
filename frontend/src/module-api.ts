/**
 * Schnittstelle des Kerns für Frontend-Teile von Modulen. Module importieren nur hieraus
 * (`import { http, Card } from "@auvo/core"`); alles andere im Kern kann sich ändern.
 *
 * Ein Modul liefert in seinem Frontend-Ordner eine `index.tsx` mit
 * `export const routes: ModuleRoute[]`. `auvo-erp modules frontend` kopiert den Ordner nach
 * `src/modules/<id>/`, die App bindet ihn beim Bauen ein.
 */
import type { ComponentType } from "react";

export { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
export { Link, useNavigate, useParams, useSearchParams } from "react-router";
export { ApiError, http, query, saveBlob } from "./api/http";
// Eigene Felder an Modulobjekten (Objekt im Backend mit ctx.add_field_entity anmelden, Schlüssel "<id>.<name>")
export { type CustomValues, type FieldDefinition, useFieldDefinitions } from "./api/fields";
export {
  type CustomEdits,
  CustomFieldCards,
  CustomFieldGrid,
  customPayload,
  formatCustomValue,
  groupDefinitions,
} from "./components/CustomFields";
export { can, useCan, useMe } from "./api/auth";
// Karten anderer Module auf eigenen Seiten anzeigen (seit 0.34), z. B. <ModuleSlot slot="artikel.item" id={id} />
export { ListCellView, ModuleSlot, useListColumns, useSlotTabs } from "./components/ModuleSlot";
// Seitenaufbau und Bausteine (seit 0.35): Detailseiten mit Kopf und Tabs, Listen, Badges,
// Hinweise, Rückfragen, Partnerauswahl, Verlauf eines Datensatzes
export {
  DetailHeader,
  type DetailTab,
  DetailTabs,
  type Figure,
  FigureItem,
  useDetailTab,
  useUnsavedChanges,
} from "./components/DetailPage";
export { type FilterOption, FilterChip, FilterChips, Pagination, SearchBar, useListParams } from "./components/listing";
export { Badge, type BadgeTone, NoticeBar, Notices, setNotices, useNotices } from "./components/feedback";
export { type AlertOptions, type ConfirmOptions, type Dialogs, type PromptOptions, useDialog } from "./components/dialog";
// Belegfluss (seit 0.75): Leiste unter dem Kopf und Inhalt des Tabs „Belegfluss“, dazu `ctx.add_flow_kind`
export { FlowBar, FlowTab } from "./components/DocumentFlow";
export { type PartyChoice, PartyPicker } from "./components/PartyPicker";
export { HistoryCard } from "./pages/audit/HistoryCard";
export { Card, CardTitle, IconButton } from "./components/ui";
export { type BarValue, StatTile, YearBars } from "./components/PartyStats";
// Widgets für das Dashboard: `export const dashboardWidgets: DashboardWidget[]` in der index.tsx (seit 0.32)
export type { DashboardWidget, WidgetProps, WidgetSetting } from "./dashboard/types";
export { Button, Checkbox, ErrorBox, Field, FieldAction, Input, orNull, Segmented, Select, Textarea } from "./components/form";
// Tabs über mehreren Seiten eines Moduls: [{ to: "/<id>/liste", label: "Liste", permission: "<id>.read" }]
export { PageTabs, type Tab } from "./components/sections";
// Belegpositionen (Angebote, Aufträge, Rechnungen): Zahlen, Vorschau der Summen, Positionseditor
export {
  type DocumentLine,
  type DraftLine,
  formatDate,
  formatMoney,
  formatNumber,
  formatSignedMoney,
  fromInput,
  type LineInput,
  type LineItemHit,
  type LineKind,
  previewTotals,
  TAX_RATES,
  toInput,
  UNITS,
} from "./lines/calc";
export {
  type ItemSearch,
  LinesEditor,
  type LineRow,
  lineRowFromItem,
  lineRowFromLine,
  linesPayload,
  type LineText,
  LineTotals,
  newLineRow,
} from "./lines/LinesEditor";
// Belege ohne Umsatzsteuer: EU, Drittland, § 13b, steuerfrei (seit 0.96)
export { partyTaxCase, type TaxCase, TaxCaseCard, type TaxParty, untaxedMode } from "./lines/TaxCaseCard";

/**
 * Karte eines Moduls in der Kundenakte: `export const partyCards: PartyCard[]` in der
 * `index.tsx`. Erscheint nur, wenn das Modul im Mandanten aktiv ist und der Benutzer das Recht
 * hat; ein Fehler in der Karte zeigt nur dort eine Meldung, die Akte bleibt bedienbar.
 */
export type PartyCard = {
  /** eindeutig innerhalb des Moduls */
  key: string;
  /** ohne dieses Recht fehlt die Karte, z. B. "rechnungen.read" */
  permission: string;
  /** Reihenfolge der Modulkarten, kleiner = weiter oben (Standard 100) */
  order?: number;
  /** Komponente nachladen, z. B. `() => import("./PartyInvoices").then((m) => m.PartyInvoices)` */
  load: () => Promise<ComponentType<{ partyId: string }>>;
};

/**
 * Kennzahlen eines Moduls in der Karte „Kennzahlen“ oben in der Kundenakte (seit 0.26):
 * `export const partyStats: PartyStats[]` in der `index.tsx`. Die Komponente gibt eine oder
 * mehrere `<StatTile>` zurück (ohne eigene Karte); Sichtbarkeit wie bei `PartyCard`.
 */
export type PartyStats = PartyCard;

/**
 * Aktion eines Moduls in der Kopfzeile der Kundenakte (seit 0.46), z. B. eine eigene
 * „Neue Mail“-Schaltfläche neben „E-Mail schreiben“: `export const partyActions:
 * PartyAction[]` in der `index.tsx`. Die Komponente bekommt `{ partyId }` und stellt selbst
 * den Knopf (sie lädt nichts); sichtbar nur mit aktivem Modul und Recht.
 */
export type PartyAction = {
  key: string;
  permission?: string;
  order?: number;
  load: () => Promise<ComponentType<{ partyId: string }>>;
};

/**
 * Karte für die Seite eines anderen Moduls (seit 0.34): `export const slotCards = {
 * "artikel.item": [{ key, permission, load }] }` in der `index.tsx`. Der Platz gehört dem Modul
 * vor dem Punkt; es zeigt ihn mit `<ModuleSlot slot="artikel.item" id={…} />` und beschreibt in
 * seiner Doku, wofür `id` steht. Sichtbar nur mit aktivem Modul und Recht, Fehler je Karte.
 */
export type SlotCard = {
  /** eindeutig innerhalb des Moduls und Platzes */
  key: string;
  permission: string;
  /** Reihenfolge, kleiner = weiter oben (Standard 100) */
  order?: number;
  load: () => Promise<ComponentType<{ id: string }>>;
};

/**
 * Tab für die Detailseite eines anderen Moduls (seit 0.35): `export const slotTabs = {
 * "artikel.item": [{ key, label, permission, load }] }`. Wie `SlotCard`, aber als eigener Tab
 * (die Seite hängt sie mit `useSlotTabs` an); `load` liefert eine Komponente mit `{ id }`.
 */
export type SlotTab = SlotCard & {
  /** Name des Tabs, z. B. "Lager" */
  label: string;
};

/** Wert einer Zelle in einer Listenspalte eines anderen Moduls. */
export type ListCell = {
  text: string;
  /** Hinweis beim Überfahren, z. B. „Summe der Varianten“ */
  title?: string;
  /** warn: hervorheben (z. B. unter Mindestbestand), muted: blass */
  tone?: "warn" | "muted";
};

/**
 * Spalte für die Liste eines anderen Moduls (seit 0.51): `export const listColumns = {
 * "artikel.items": [{ key, label, permission, fetch }] }` in der `index.tsx`. Der Platz gehört
 * dem Modul vor dem Punkt; die Liste zeigt die Spalten über `useListColumns`. `fetch` holt die
 * Werte für alle Zeilen der Seite in einem Aufruf (IDs wie in der Doku des Platzes); fehlende
 * Zeilen bleiben leer. Sichtbar nur mit aktivem Modul und Recht; sortieren lässt sich danach
 * nicht.
 */
export type ListColumn = {
  /** eindeutig innerhalb des Moduls und Platzes */
  key: string;
  /** Überschrift der Spalte */
  label: string;
  permission: string;
  /** Reihenfolge, kleiner = weiter links (Standard 100) */
  order?: number;
  align?: "left" | "right";
  fetch: (ids: string[]) => Promise<Record<string, ListCell>>;
};

/**
 * Karte eines Moduls auf der Seite „Mein Konto“ (seit 0.46): `export const accountCards:
 * AccountCard[]` in der `index.tsx`. Die Komponente bekommt keine Props (eigene Daten holt sie
 * über die API, immer nur für den angemeldeten Benutzer); sichtbar nur, wenn das Modul im
 * Mandanten aktiv ist und der Benutzer das optionale `permission` hat.
 */
export type AccountCard = {
  key: string;
  permission?: string;
  order?: number;
  load: () => Promise<ComponentType>;
};

export type ModuleRoute = {
  /** Pfad ohne führenden Schrägstrich; muss die Modul-ID sein oder mit `<id>/` beginnen. */
  path: string;
  /** Seite nachladen (eigene JS-Datei), z. B. `() => import("./Liste").then((m) => m.Liste)`. */
  load: () => Promise<ComponentType>;
};
