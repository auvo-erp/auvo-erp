// Datenzugriff und Hilfen für den Rechnungsimport (/api/eingangsrechnungen/import, seit 0.9).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Status = "pending" | "imported" | "duplicate" | "unrecognized" | "error";

export const STATUS_LABEL: Record<Status, string> = {
  pending: "Wartet",
  imported: "Eingelesen",
  duplicate: "Dublette",
  unrecognized: "Nicht erkannt",
  error: "Fehler",
};
/** Filter der Liste in dieser Reihenfolge. Ohne Wert (Standard): „Zu prüfen“, also alles, bei dem
 *  noch etwas zu tun ist, auch eingelesene, deren Beleg noch ein Entwurf ist. „Gebucht“: Beleg
 *  gebucht (auch bezahlt). Stornierte und gelöschte Entwürfe nur unter „Alle“. */
export type Filter = Status | "booked" | "all";
export const FILTERS: { label: string; status?: Filter }[] = [
  { label: "Zu prüfen" },
  { label: "Dubletten", status: "duplicate" },
  { label: "Nicht erkannt", status: "unrecognized" },
  { label: "Fehler", status: "error" },
  { label: "Gebucht", status: "booked" },
  { label: "Alle", status: "all" },
];
/** Wert für `status` der API zum Filter der Oberfläche */
export function apiStatus(filter: Filter | undefined): string | undefined {
  if (filter === undefined) return "open";
  return filter === "all" ? undefined : filter;
}

export type InvoiceState = "draft" | "booked" | "cancelled" | "deleted";
const INVOICE_LABEL: Record<InvoiceState, string> = {
  draft: "Entwurf",
  booked: "Gebucht",
  cancelled: "Storniert",
  deleted: "Entwurf gelöscht",
};
/** Angezeigter Status: bei übernommenen der Stand des Belegs in den Eingangsrechnungen. */
export function statusLabel(x: Import): string {
  if (x.status === "imported" && x.invoice_state) return INVOICE_LABEL[x.invoice_state];
  return STATUS_LABEL[x.status];
}
/** Link zum Beleg (Text und Ziel) oder null, wenn es keinen (mehr) gibt. */
export function invoiceLink(x: Import): { to: string; label: string } | null {
  if (!x.invoice_id || !x.invoice_state || x.invoice_state === "deleted") return null;
  const to = `/eingangsrechnungen/${x.invoice_id}`;
  if (x.invoice_state === "draft") return { to, label: "Zum Entwurf" };
  return { to, label: x.invoice_doc_number ? `Zum Beleg ${x.invoice_doc_number}` : "Zum Beleg" };
}

export type Import = {
  id: string;
  source: "upload" | "mail" | "inbox";
  mail_from: string | null;
  mail_subject: string | null;
  /** Mail im eigenen Posteingang, aus der die Rechnung stammt */
  mail_path: string | null;
  received_at: string | null;
  filename: string;
  size: number;
  has_file: boolean;
  attachments: string[];
  format: string | null;
  format_label: string | null;
  status: Status;
  duplicate_reason: "file" | "number" | null;
  message: string | null;
  supplier_name: string | null;
  invoice_number: string | null;
  total_gross: string | null;
  invoice_id: string | null;
  /** Beleg in den Eingangsrechnungen: Entwurf, gebucht (auch bezahlt), storniert, Entwurf gelöscht */
  invoice_state: InvoiceState | null;
  /** interne Belegnummer, sobald gebucht */
  invoice_doc_number: string | null;
  created_at: string;
  can_accept: boolean;
};
export type ImportList = { items: Import[]; total: number; counts: Partial<Record<Status | "open" | "booked", number>> };
export type UploadResult = { items: Import[]; errors: { filename: string; message: string }[] };
export type Mailbox = {
  enabled: boolean;
  host: string | null;
  started_at: string | null;
  finished_at: string | null;
  result: number | null;
  error: string | null;
  last_success_at: string | null;
};

const BASE = "/api/eingangsrechnungen/import";
const KEY = ["eingangsrechnungen", "import"];
export const MAX_FILES = 50;
export const MAX_SIZE = 20 * 1024 * 1024;

export type ListParams = { status?: string; q?: string; limit?: number; offset?: number };

export function useImports(params: ListParams) {
  return useQuery({
    queryKey: [...KEY, "list", params],
    queryFn: () => http.get<ImportList>(`${BASE}/imports${query(params)}`),
    // Postfach läuft im Hintergrund: Liste regelmäßig auffrischen
    refetchInterval: 60_000,
  });
}

export function useMailbox() {
  return useQuery({
    queryKey: [...KEY, "mailbox"],
    queryFn: () => http.get<Mailbox>(`${BASE}/mailbox`),
    refetchInterval: 60_000,
  });
}

function useImportMutation<T, V>(fn: (vars: V) => Promise<T>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      // Liste des Imports und neue Entwürfe in den Eingangsrechnungen
      void client.invalidateQueries({ queryKey: ["eingangsrechnungen"] });
    },
  });
}

export function useUpload() {
  return useImportMutation((files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return http.upload<UploadResult>(`${BASE}/imports`, form);
  });
}

export function useAction() {
  return useImportMutation(({ id, action }: { id: string; action: "accept" | "retry" }) =>
    http.post<Import>(`${BASE}/imports/${id}/${action}`),
  );
}

export function useRemove() {
  return useImportMutation((id: string) => http.del(`${BASE}/imports/${id}`));
}

/** Möglicher Beleg einer Mail im Posteingang (seit 0.77). */
export type InboxFile = {
  attachment_id: string;
  filename: string;
  /** weitere Dateien desselben Belegs, z. B. das PDF zur XRechnung */
  also: string[];
  entry: Import | null;
  /** hängt ohne Import an einem Beleg */
  invoice_id: string | null;
  invoice_number: string | null;
};

const inboxUrl = (messageId: string) => `${BASE}/inbox/${messageId}`;

export function useInboxFiles(messageId: string) {
  return useQuery({
    queryKey: [...KEY, "inbox", messageId],
    queryFn: () => http.get<InboxFile[]>(inboxUrl(messageId)),
  });
}

export function useTakeOver(messageId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (attachmentId: string) => http.post<InboxFile[]>(inboxUrl(messageId), { attachment_id: attachmentId }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["eingangsrechnungen"] });
      // Die Mail ist jetzt gelesen und dem Lieferanten zugeordnet
      void client.invalidateQueries({ queryKey: ["posteingang"] });
      void client.invalidateQueries({ queryKey: ["correspondence"] });
    },
  });
}

/** Lässt sich der Anhang (wieder) übernehmen? Nach gelöschtem Entwurf oder Storno: ja. */
export function canTakeOver(f: InboxFile): boolean {
  if (f.invoice_id) return false;
  return !f.entry || (!f.entry.has_file && (f.entry.invoice_state === "deleted" || f.entry.invoice_state === "cancelled"));
}

/** Dateien vor dem Hochladen prüfen: nur PDF und XML, höchstens 20 MB, höchstens 50 auf einmal. */
export function checkFiles(files: File[]): { ok: File[]; rejected: { filename: string; message: string }[] } {
  const ok: File[] = [];
  const rejected: { filename: string; message: string }[] = [];
  for (const f of files) {
    if (!/\.(pdf|xml)$/i.test(f.name)) rejected.push({ filename: f.name, message: "Nur PDF oder XML (E-Rechnung)" });
    else if (f.size > MAX_SIZE) rejected.push({ filename: f.name, message: "Die Datei ist größer als 20 MB" });
    else if (ok.length >= MAX_FILES) rejected.push({ filename: f.name, message: `Höchstens ${MAX_FILES} Dateien auf einmal` });
    else ok.push(f);
  }
  return { ok, rejected };
}

/** Kurzer Hinweis, was beim Eintrag zu tun ist. */
export function nextStep(x: Import): string | null {
  if (x.invoice_state === "deleted" && !x.has_file)
    return "Der Entwurf wurde gelöscht: Datei erneut hochladen, um ihn neu anzulegen";
  if (x.invoice_state === "cancelled" && !x.has_file)
    return "Der Beleg wurde storniert: Datei erneut hochladen, um ihn neu zu erfassen";
  if (x.invoice_state === "deleted") return "Der verknüpfte Beleg wurde gelöscht: erneut versuchen";
  if (x.status === "duplicate" && x.duplicate_reason === "file") return "Datei gehört schon zu einem Beleg";
  if (x.status === "duplicate") return "Gleiche Nummer und gleicher Betrag: prüfen, dann trotzdem übernehmen";
  if (x.status === "unrecognized") return "Keine Rechnung erkannt: als leeren Entwurf übernehmen oder entfernen";
  if (x.status === "error") return "Übernahme gescheitert: erneut versuchen oder entfernen";
  if (x.status === "imported" && x.invoice_state === "draft") return "Entwurf prüfen und buchen";
  return null;
}
