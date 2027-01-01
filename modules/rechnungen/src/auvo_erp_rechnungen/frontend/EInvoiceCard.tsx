import { FileCheck2, FileDown } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, http, saveBlob } from "@auvo/core";

import type { EInvoiceCheck, Invoice } from "./api";

/**
 * E-Rechnung an der Rechnung (seit 0.8): im Entwurf „E-Rechnung prüfen“ (Modul E-Rechnung
 * erzeugt und validiert, ohne etwas zu speichern), danach die aufbewahrten Dateien.
 * `beforeCheck` speichert ungespeicherte Änderungen (false = abbrechen).
 */
export function EInvoiceCard({
  invoice,
  beforeCheck,
}: {
  invoice: Invoice;
  beforeCheck: () => Promise<boolean>;
}) {
  const [results, setResults] = useState<EInvoiceCheck[] | null>(null);
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const draft = invoice.status === "draft";
  const base = `/api/rechnungen/invoices/${invoice.id}`;

  async function check() {
    setMessage(null);
    setResults(null);
    if (!(await beforeCheck())) return;
    setChecking(true);
    try {
      setResults(await http.post<EInvoiceCheck[]>(`${base}/einvoice-check`));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    } finally {
      setChecking(false);
    }
  }

  async function download(fileId: string, filename: string) {
    setMessage(null);
    try {
      saveBlob(await http.blob(`${base}/files/${fileId}`), filename);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  const ok = results !== null && results.every((r) => r.errors.length === 0);

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="E-Rechnung"
        sub={draft ? "Wird beim Festschreiben erzeugt und geprüft." : "Mit der Rechnung aufbewahrt."}
      />
      <ErrorBox message={message} />
      {draft && (
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={check} disabled={checking}>
            <FileCheck2 size={15} aria-hidden="true" /> {checking ? "Prüft …" : "E-Rechnung prüfen"}
          </Button>
          {results !== null && results.length === 0 && (
            <span role="status" className="text-muted">
              Kein Modul mit Prüfung aktiv.
            </span>
          )}
          {results !== null && results.length > 0 && (
            <span role="status" className={ok ? "text-good-text" : "text-warn-text"}>
              {ok ? "Keine Fehler gefunden" : "Fehler gefunden, Festschreiben nicht möglich"}
            </span>
          )}
        </div>
      )}
      {results?.map((r, i) => (
        <div key={i} className="flex flex-col gap-1">
          {r.summary && <p className="m-0 font-medium">{r.summary}</p>}
          {r.errors.length > 0 && (
            <ul className="m-0 pl-5 text-warn-text" aria-label="Fehler">
              {r.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
          {r.warnings.length > 0 && (
            <ul className="m-0 pl-5 text-muted" aria-label="Hinweise">
              {r.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      ))}
      {!draft && invoice.files.length === 0 && (
        <p className="m-0 text-muted">Keine E-Rechnung zu dieser Rechnung (Format „Nur PDF“ oder vor Einführung).</p>
      )}
      {invoice.files.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
          {invoice.files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center gap-3">
              <Button variant="ghost" onClick={() => download(f.id, f.filename)}>
                <FileDown size={15} aria-hidden="true" /> {f.label}
              </Button>
              <span className="font-mono text-[12px] text-faint">{f.filename}</span>
              {f.send && <span className="text-[12.5px] text-muted">wird beim Versand angehängt</span>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
