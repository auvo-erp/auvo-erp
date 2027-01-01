import { Download, FileText } from "lucide-react";
import { useState } from "react";

import { ApiError, saveBlob } from "../../api/http";
import { type PrivacySettings, registerFile, type SettingsInput, usePeriods, usePrivacySettings, useSaveSettings } from "../../api/privacy";
import { Button, ErrorBox, Field, Input, orNull, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

function values(data: PrivacySettings): SettingsInput {
  const { saved: _saved, ...rest } = data;
  return rest;
}

function Saved({ show }: { show: boolean }) {
  return show ? (
    <span role="status" className="text-good-text">
      Gespeichert.
    </span>
  ) : null;
}

// ---------- Fristen ----------

export function PeriodsTab() {
  const { data, error } = usePrivacySettings();
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="text-muted">Lädt …</p>;
  return <PeriodsForm data={data} />;
}

const FIELDS = [
  { key: "document_years", label: "Belege (Jahre)", min: 8, hint: "Rechnungen und andere Buchungsbelege, mindestens 8" },
  { key: "letter_years", label: "Geschäftsbriefe (Jahre)", min: 6, hint: "Angebote, Aufträge, Briefe, Mails, mindestens 6" },
  { key: "contact_years", label: "Kontakte ohne Auftrag (Jahre)", min: 1, hint: "seit dem letzten Kontakt" },
] as const;

function PeriodsForm({ data }: { data: PrivacySettings }) {
  const save = useSaveSettings();
  const periods = usePeriods();
  const [years, setYears] = useState(() => Object.fromEntries(FIELDS.map((f) => [f.key, String(data[f.key])])));
  const errors = save.error instanceof ApiError ? save.error.fields : {};

  return (
    <>
      <Card>
        <CardTitle
          title="Fristen"
          sub="Belege und Geschäftsbriefe zählen ab dem Ende des Kalenderjahres. Hängen Belege zusammen, etwa Rechnung und Storno, gilt der jüngste. Rechnungen zu Anlagegütern bleiben bis nach dem Abgang."
        />
        <form
          className="mt-3 flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate({
              ...values(data),
              document_years: Number(years.document_years),
              letter_years: Number(years.letter_years),
              contact_years: Number(years.contact_years),
            });
          }}
        >
          <ErrorBox message={save.error?.message} />
          <div className="grid items-start gap-3 sm:grid-cols-3">
            {FIELDS.map((f) => (
              <Field key={f.key} label={f.label} hint={f.hint} error={errors[f.key]}>
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    required
                    min={f.min}
                    max={30}
                    value={years[f.key]}
                    onChange={(e) => setYears({ ...years, [f.key]: e.target.value })}
                  />
                )}
              </Field>
            ))}
          </div>
          <div className="flex items-center gap-3">
            <Button variant="primary" type="submit" disabled={save.isPending}>
              Speichern
            </Button>
            <Saved show={save.isSuccess} />
          </div>
        </form>
      </Card>
      <Card>
        <CardTitle title="Wird täglich von selbst gelöscht" sub="Diese Daten räumt das ERP ohne Rückfrage auf. Die Fristen der Module änderst du unter Einstellungen → Module." />
        <div className="mt-3 empty:hidden">
          <ErrorBox message={periods.error?.message} />
        </div>
        <dl className="m-0 mt-2">
          {periods.data?.map((p) => (
            <div key={p.label} className="flex flex-wrap justify-between gap-x-3 border-b border-line-soft py-2 last:border-0">
              <dt>{p.label}</dt>
              <dd className="m-0 text-muted">nach {p.text.replace("Jahre", "Jahren").replace("Monate", "Monaten")}</dd>
            </div>
          ))}
        </dl>
      </Card>
    </>
  );
}

// ---------- Verarbeitungsverzeichnis ----------

export function RegisterTab() {
  const { data, error } = usePrivacySettings();
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="text-muted">Lädt …</p>;
  return <RegisterForm data={data} />;
}

function RegisterForm({ data }: { data: PrivacySettings }) {
  const save = useSaveSettings();
  const [notes, setNotes] = useState(data.register_notes ?? "");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  async function download(format: "pdf" | "odt") {
    setBusy(true);
    setFailed(null);
    try {
      saveBlob(await registerFile(format), `Verarbeitungsverzeichnis.${format}`);
    } catch (e) {
      setFailed((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardTitle
        title="Verarbeitungsverzeichnis"
        sub="Entwurf nach Art. 30 DSGVO aus den eingeschalteten Modulen, deinen Fristen und Firmendaten. Prüfe ihn und fülle aus, wo „bitte ergänzen“ steht. Was außerhalb des ERP läuft, etwa Webseite oder Telefonanlage, fehlt darin."
      />
      <form
        className="mt-3 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ ...values(data), register_notes: orNull(notes) });
        }}
      >
        <ErrorBox message={failed ?? save.error?.message} />
        <Field label="Eigene Ergänzungen" hint="Steht am Ende des Verzeichnisses, zum Beispiel Datensicherung oder Webseite">
          {(id) => <Textarea id={id} rows={5} value={notes} maxLength={5000} onChange={(e) => setNotes(e.target.value)} />}
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" disabled={save.isPending || notes.trim() === (data.register_notes ?? "")}>
            Ergänzungen speichern
          </Button>
          <Saved show={save.isSuccess} />
        </div>
      </form>
      <div className="mt-4 flex flex-wrap gap-2 border-t border-line-soft pt-4">
        <Button variant="primary" disabled={busy} onClick={() => download("pdf")}>
          <Download size={15} aria-hidden="true" /> {busy ? "Wird erstellt …" : "Als PDF"}
        </Button>
        <Button disabled={busy} onClick={() => download("odt")}>
          <FileText size={15} aria-hidden="true" /> Zum Bearbeiten (ODT)
        </Button>
      </div>
    </Card>
  );
}
