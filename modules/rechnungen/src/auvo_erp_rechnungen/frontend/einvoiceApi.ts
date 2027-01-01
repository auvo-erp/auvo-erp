// E-Rechnung (seit 0.11 Teil der Rechnungen, vorher Modul „erechnung“): /api/rechnungen/einvoice.
import { http, useQuery } from "@auvo/core";

import type { EInvoiceFormat } from "./api";

export type Format = "zugferd" | "xrechnung";

export type Status = {
  validator: string | null; // Name und Version, null = Prüfdienst nicht erreichbar
  strict: boolean;
  /** Format für Kunden mit „Standard“ (Einstellung der Rechnungen) */
  default_format: EInvoiceFormat;
  formats: Record<Format, string>;
};

export type SampleResult = {
  errors: string[];
  warnings: string[];
  summary: string;
  xml_base64: string | null;
  filename: string;
};

export function useEInvoiceStatus(enabled = true) {
  return useQuery({
    queryKey: ["rechnungen", "einvoice", "status"],
    queryFn: () => http.get<Status>("/api/rechnungen/einvoice/status"),
    enabled,
  });
}

export function checkSample(format: Format) {
  return http.post<SampleResult>("/api/rechnungen/einvoice/sample", { format });
}

/** XML aus Base64 als Datei (UTF-8 unverändert). */
export function xmlBlob(base64: string): Blob {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  return new Blob([bytes], { type: "application/xml" });
}
