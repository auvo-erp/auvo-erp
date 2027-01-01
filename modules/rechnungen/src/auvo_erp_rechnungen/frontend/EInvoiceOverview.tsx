import { CircleCheck, CircleAlert, FileDown } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Link, saveBlob } from "@auvo/core";

import { EINVOICE_LABEL } from "./api";
import { checkSample, type Format, type SampleResult, useEInvoiceStatus, xmlBlob } from "./einvoiceApi";

/** Stand der E-Rechnung: Prüfdienst, strenge Prüfung, Beispielrechnung mit den eigenen Firmendaten. */
export function EInvoiceOverview() {
  const status = useEInvoiceStatus();
  const [result, setResult] = useState<SampleResult | null>(null);
  const [busy, setBusy] = useState<Format | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function run(format: Format) {
    setMessage(null);
    setResult(null);
    setBusy(format);
    try {
      setResult(await checkSample(format));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    } finally {
      setBusy(null);
    }
  }

  const ok = result !== null && result.errors.length === 0;

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">E-Rechnung</h1>
      <Card className="flex flex-col gap-3">
        <CardTitle
          title="Prüfdienst"
          sub="Jede E-Rechnung wird beim Festschreiben mit dem KoSIT-Validator geprüft."
        />
        {status.isError && <ErrorBox message={status.error.message} />}
        {status.data && (
          <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5">
            <dt className="text-muted">Validator</dt>
            <dd className="m-0" role="status">
              {status.data.validator ? (
                <span className="inline-flex items-center gap-1.5 text-good-text">
                  <CircleCheck size={15} aria-hidden="true" /> {status.data.validator}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 text-warn-text">
                  <CircleAlert size={15} aria-hidden="true" /> nicht erreichbar
                </span>
              )}
            </dd>
            <dt className="text-muted">Standardformat</dt>
            <dd className="m-0">{EINVOICE_LABEL[status.data.default_format]} (für Kunden mit „Standard“)</dd>
            <dt className="text-muted">Strenge Prüfung</dt>
            <dd className="m-0">
              {status.data.strict ? "an: Regelverstöße verhindern das Festschreiben" : "aus: Regelverstöße nur als Hinweis"}
            </dd>
            <dt className="text-muted">Formate</dt>
            <dd className="m-0">{Object.values(status.data.formats).join(", ")}</dd>
          </dl>
        )}
        <p className="m-0 text-muted">
          Standardformat, Ansprechpartner und strenge Prüfung stehen unter{" "}
          <Link to="/system/module/rechnungen" className="text-blue">
            System → Module → Rechnungen
          </Link>
          , das Format je Kunde in der Kundenakte.
        </p>
      </Card>

      <Card className="flex flex-col gap-3">
        <CardTitle
          title="Beispielrechnung prüfen"
          sub="Erzeugt eine Rechnung an einen erfundenen Kunden mit Ihren Firmendaten und prüft sie. Es wird nichts gespeichert."
        />
        <ErrorBox message={message} />
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={() => run("zugferd")} disabled={busy !== null}>
            {busy === "zugferd" ? "Prüft …" : "ZUGFeRD prüfen"}
          </Button>
          <Button onClick={() => run("xrechnung")} disabled={busy !== null}>
            {busy === "xrechnung" ? "Prüft …" : "XRechnung prüfen"}
          </Button>
          {result && (
            <span role="status" className={ok ? "text-good-text" : "text-warn-text"}>
              {result.summary}: {ok ? "keine Fehler gefunden" : "Fehler gefunden"}
            </span>
          )}
        </div>
        {result && result.errors.length > 0 && (
          <ul className="m-0 pl-5 text-warn-text" aria-label="Fehler">
            {result.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        )}
        {result && result.warnings.length > 0 && (
          <ul className="m-0 pl-5 text-muted" aria-label="Hinweise">
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        {result?.xml_base64 && (
          <div>
            <Button variant="ghost" onClick={() => saveBlob(xmlBlob(result.xml_base64!), result.filename)}>
              <FileDown size={15} aria-hidden="true" /> XML herunterladen
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}
