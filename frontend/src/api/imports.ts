// Import aus CSV und Excel (/api/imports, seit 0.92). Der Server speichert die Datei nicht,
// deshalb geht sie bei jedem Schritt erneut mit.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, saveBlob } from "./http";

export type ImportOption = {
  key: string;
  label: string;
  hint: string;
  default: string;
  choices: { value: string; label: string }[];
};

export type ImportKind = {
  key: string;
  label: string;
  description: string;
  options: ImportOption[];
  max_rows: number;
  max_bytes: number;
};

export type ImportTarget = {
  key: string;
  label: string;
  group: string;
  hint: string;
  /** mehrere Spalten möglich, z. B. je Merkmal eine */
  repeat: boolean;
};
export type FileColumn = { index: number; header: string; samples: string[]; target: string | null };

export type ImportPreview = {
  rows: number;
  notes: string[];
  columns: ImportTarget[];
  file_columns: FileColumn[];
  options: Record<string, string>;
};

export type ImportSettings = {
  /** Spalte der Datei → Angabe */
  mapping: Record<number, string>;
  options: Record<string, string>;
  update: boolean;
  /** Zeilen, die trotz möglicher Dublette übernommen werden */
  release: number[];
};

export type EntryStatus = "created" | "changed" | "unchanged" | "skipped" | "rejected";

export type ImportEntry = {
  line: number;
  lines: number;
  ref: string;
  name: string;
  status: EntryStatus;
  messages: string[];
  changes: string[];
  release: boolean;
};

export type ImportReport = {
  applied: boolean;
  counts: Record<EntryStatus, number>;
  notes: string[];
  entries: ImportEntry[];
};

export const STATUS_LABEL: Record<EntryStatus, string> = {
  created: "neu",
  changed: "geändert",
  unchanged: "unverändert",
  skipped: "übersprungen",
  rejected: "abgelehnt",
};

export function useImportKinds() {
  return useQuery({ queryKey: ["imports"], queryFn: () => http.get<ImportKind[]>("/api/imports") });
}

export async function downloadTemplate(kind: ImportKind): Promise<void> {
  saveBlob(await http.blob(`/api/imports/${kind.key}/template`), `Muster ${kind.label}.csv`);
}

function form(file: File): FormData {
  const data = new FormData();
  data.append("file", file);
  return data;
}

export function useImportPreview() {
  return useMutation({
    mutationFn: ({ kind, file }: { kind: string; file: File }) =>
      http.upload<ImportPreview>(`/api/imports/${kind}/preview`, form(file)),
  });
}

export function useImportRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, file, ...params }: ImportSettings & { kind: string; file: File; apply: boolean }) => {
      const data = form(file);
      data.append("data", JSON.stringify(params));
      return http.upload<ImportReport>(`/api/imports/${kind}/run`, data);
    },
    onSuccess: (report) => (report.applied ? client.invalidateQueries() : undefined),
  });
}

/** Text für eine CSV-Zelle; nichts darf beim Öffnen als Formel gelten. */
function cell(value: string | number): string {
  const text = String(value);
  const safe = typeof value === "string" && /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return /[";\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

export function reportCsv(report: ImportReport): string {
  const rows = report.entries.map((e) => [
    e.line,
    e.ref,
    e.name,
    STATUS_LABEL[e.status],
    [...(e.changes.length ? [`Geändert: ${e.changes.join(", ")}`] : []), ...e.messages].join(" · "),
  ]);
  return `\ufeff${[["Zeile", "Nummer", "Name", "Ergebnis", "Hinweise"], ...rows]
    .map((r) => r.map(cell).join(";"))
    .join("\r\n")}\r\n`;
}
