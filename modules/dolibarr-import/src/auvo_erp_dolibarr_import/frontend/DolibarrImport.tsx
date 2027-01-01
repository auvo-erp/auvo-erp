import { CheckCircle2, Download, FlaskConical } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, Input, useDialog, useQueryClient } from "@auvo/core";

import {
  type Entry,
  importableFields,
  parseNumbers,
  type Report,
  runInvoices,
  runStep,
  STATUS_LABEL,
  type Status,
  type Step,
  summary,
  useStatus,
  visibleEntries,
} from "./api";

export function DolibarrImport() {
  const status = useStatus();
  const s = status.data;
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Dolibarr-Import</h1>
        <p className="mt-1 mb-0 text-muted">
          Übernimmt Kunden, Artikel und Rechnungen aus Dolibarr. Jeder Schritt zuerst als Probelauf (ändert nichts),
          dann übernehmen. Wiederholbar: schon übernommene Datensätze werden aktualisiert, nicht doppelt angelegt.
        </p>
      </div>
      {status.isError && <ErrorBox message={status.error.message} />}
      {status.isLoading && <p className="m-0 text-muted">Verbindung wird geprüft …</p>}
      {s && <Connection status={s} />}
      {s?.connected && <Steps status={s} />}
    </div>
  );
}

function Connection({ status: s }: { status: Status }) {
  const qc = useQueryClient();
  const c = s.counts;
  return (
    <Card className="flex flex-col gap-2">
      <CardTitle title="Verbindung" sub="Nur lesend; Zugang in ~/.auvo-db.env (AUVO_DOLIBARR_URL, AUVO_DOLIBARR_DOCUMENTS)" />
      {!s.configured && (
        <p className="m-0">
          Noch nicht eingerichtet: <code>AUVO_DOLIBARR_URL</code> in <code>~/.auvo-db.env</code> eintragen und die API
          neu starten.
        </p>
      )}
      <ErrorBox message={s.error} />
      {c && (
        <p className="m-0">
          {c.customers} Kunden/Interessenten, {c.suppliers} Lieferanten, {c.contacts} Ansprechpartner,{" "}
          {c.bank_accounts ?? 0} Bankverbindungen · {c.items} Artikel
          mit {c.variants} Varianten · {c.invoices} Rechnungen und Gutschriften ({c.drafts} Entwürfe/Proforma werden
          nicht übernommen)
        </p>
      )}
      {s.connected && s.documents_denied && (
        <p className="m-0 text-warn-text">
          Der Dienst darf den Ordner mit den Original-PDFs nicht lesen. Im Betrieb ist alles unter <code>/home</code> gesperrt:
          Kopie z. B. nach <code>/var/lib/auvo-erp</code> legen und <code>AUVO_DOLIBARR_DOCUMENTS</code> anpassen. Ohne PDF
          werden Rechnungen abgelehnt.
        </p>
      )}
      {s.connected && !s.documents && !s.documents_denied && (
        <p className="m-0 text-warn-text">
          Ordner mit den Original-PDFs fehlt: <code>AUVO_DOLIBARR_DOCUMENTS</code> auf die Kopie von{" "}
          <code>documents</code> setzen. Ohne PDF werden Rechnungen abgelehnt.
        </p>
      )}
      <div>
        <Button variant="ghost" onClick={() => qc.invalidateQueries({ queryKey: ["dolibarr", "status"] })}>
          Erneut prüfen
        </Button>
      </div>
    </Card>
  );
}

function Steps({ status }: { status: Status }) {
  const fields = importableFields(status);
  const [selected, setSelected] = useState<Set<string>>(() => new Set(fields.map((f) => f.id)));
  const toggle = (id: string, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const [skip, setSkip] = useState("");
  const [skipInvoices, setSkipInvoices] = useState("");
  const invoiceNumbers = status.invoice_numbers;
  return (
    <>
      <StepCard
        step="customers"
        title="1. Kunden und Lieferanten"
        sub="Mit Ansprechpartnern, Anschrift, Leitweg-ID, Rechnungsformat und Zusatzfeldern. Kundennummern bleiben, der Nummernkreis läuft dahinter weiter (siehe Bericht). Lieferantennummer als eigenes Feld."
        body={{ fields: [...selected], skip: parseNumbers(skip) }}
      >
        <Field label="Nicht übernehmen" hint="Kundennummern, durch Komma getrennt, z. B. Testkunden">
          {(id) => <Input id={id} value={skip} onChange={(e) => setSkip(e.target.value)} placeholder="100001" />}
        </Field>
        {fields.length > 0 && (
          <fieldset className="m-0 flex flex-col gap-1 border-0 p-0">
            <legend className="mb-1 text-[12.5px] font-semibold">Zusatzfelder übernehmen (als eigene Felder)</legend>
            {fields.map((f) => (
              <div key={f.id} className="flex flex-wrap items-baseline gap-2">
                <Checkbox
                  label={`${f.label} (${f.entity === "party" ? "Kunde" : "Ansprechpartner"}, ${f.dolibarr_type})`}
                  checked={selected.has(f.id)}
                  onChange={(e) => toggle(f.id, e.target.checked)}
                />
                {f.note && <span className="text-[12px] text-muted">{f.note}</span>}
              </div>
            ))}
            {(status.extrafields ?? [])
              .filter((f) => f.field_type === null)
              .map((f) => (
                <p key={f.id} className="m-0 text-[12px] text-muted">
                  {f.label}: {f.note}
                </p>
              ))}
          </fieldset>
        )}
      </StepCard>
      <StepCard
        step="items"
        title="2. Artikel"
        sub="Mit Varianten (feste Preise aus Dolibarr) und Warengruppe aus der ersten Kategorie; ohne Bestände."
      />
      <StepCard
        step="invoices"
        title="3. Rechnungen"
        sub={`Festgeschriebene Rechnungen und Gutschriften (als Rechnungskorrektur) mit Original-PDF und Zahlungen, in Paketen. ${
          invoiceNumbers?.last
            ? `Danach vergibt AuVo Rechnungsnummern ab Zählerstand ${invoiceNumbers.last + 1} (Maske ${invoiceNumbers.mask}).`
            : "Den Nummernkreis danach unter System → Nummernkreise prüfen."
        } Erst nach Kunden und Artikeln.`}
        body={{ skip: parseNumbers(skipInvoices) }}
      >
        <Field label="Nicht übernehmen" hint="Rechnungsnummern, durch Komma getrennt, z. B. Testbelege">
          {(id) => (
            <Input id={id} value={skipInvoices} onChange={(e) => setSkipInvoices(e.target.value)} placeholder="000001" />
          )}
        </Field>
      </StepCard>
      <StepCard
        step="bank-accounts"
        title="4. Bankverbindungen (nachträglich)"
        sub="Ergänzt nur die Bankverbindungen (IBAN, BIC, Kontoinhaber) bei schon übernommenen Kunden; Name, Adressen und alles in AuVo Geänderte bleiben unberührt, vorhandene IBANs werden nicht doppelt angelegt. Neue Kunden bringen ihre Bankverbindungen im Schritt 1 schon mit."
      />
    </>
  );
}

function StepCard({
  step,
  title,
  sub,
  body,
  children,
}: {
  step: Step;
  title: string;
  sub: string;
  body?: Record<string, unknown>;
  children?: React.ReactNode;
}) {
  const dialog = useDialog();
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState<"dry" | "apply" | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(apply: boolean) {
    if (apply && !(await dialog.confirm({ title: `${title}: jetzt übernehmen?`, confirmLabel: "Übernehmen" }))) return;
    setBusy(apply ? "apply" : "dry");
    setError(null);
    setReport(null);
    setProgress(null);
    try {
      const result =
        step === "invoices"
          ? await runInvoices(
              apply,
              (done, total) => setProgress(`${done} von ${total} Belegen`),
              (body?.skip as string[] | undefined) ?? [],
            )
          : await runStep(step, apply, body);
      setReport(result);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    } finally {
      setBusy(null);
      setProgress(null);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title={title} sub={sub} />
      {children}
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => run(false)} disabled={busy !== null}>
          <FlaskConical size={15} aria-hidden="true" /> Probelauf
        </Button>
        <Button variant="primary" onClick={() => run(true)} disabled={busy !== null}>
          <Download size={15} aria-hidden="true" /> Übernehmen
        </Button>
        {busy && (
          <span role="status" className="text-muted">
            {busy === "dry" ? "Probelauf" : "Übernahme"} läuft{progress ? `: ${progress}` : " …"}
          </span>
        )}
      </div>
      <ErrorBox message={error} />
      {report && <ReportView report={report} />}
    </Card>
  );
}

export function ReportView({ report }: { report: Report }) {
  const [showUnchanged, setShowUnchanged] = useState(false);
  const entries = visibleEntries(report.entries, showUnchanged);
  return (
    <div className="flex flex-col gap-2 border border-line-soft bg-head p-3">
      <p className="m-0 flex items-center gap-2 font-semibold">
        {report.applied && <CheckCircle2 size={15} aria-hidden="true" className="text-good" />}
        {report.applied ? "Übernommen" : "Probelauf (nichts geändert)"}: {summary(report.counts)}
      </p>
      {report.notes.map((n) => (
        <p key={n} className="m-0 text-[12.5px]">
          {n}
        </p>
      ))}
      <Checkbox
        label="Auch unveränderte Datensätze zeigen"
        checked={showUnchanged}
        onChange={(e) => setShowUnchanged(e.target.checked)}
      />
      {entries.length > 0 && (
        <table className="w-full border-collapse text-[12.5px]">
          <thead>
            <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="py-1 font-semibold">NR.</th>
              <th className="py-1 font-semibold">NAME</th>
              <th className="py-1 font-semibold">ERGEBNIS</th>
              <th className="py-1 font-semibold">HINWEISE</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <EntryRow key={`${e.status}-${e.dolibarr_id}`} entry={e} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function EntryRow({ entry: e }: { entry: Entry }) {
  const tone = e.status === "rejected" ? "text-warn-text" : e.status === "skipped" ? "text-muted" : "";
  return (
    <tr className="border-t border-line-soft align-top">
      <td className="py-1.5 pr-2 font-mono">{e.ref || "–"}</td>
      <td className="py-1.5 pr-2">{e.name || "–"}</td>
      <td className={`py-1.5 pr-2 whitespace-nowrap ${tone}`}>{STATUS_LABEL[e.status]}</td>
      <td className="py-1.5">
        {e.changes.length > 0 && <div className="text-muted">Geändert: {e.changes.join(", ")}</div>}
        {e.messages.map((m) => (
          <div key={m}>{m}</div>
        ))}
      </td>
    </tr>
  );
}
