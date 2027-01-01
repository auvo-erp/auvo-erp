import { ImageUp, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { Company, CompanyInput } from "../../api/documents";
import { useCompany, useDeleteLogo, useLogo, useSaveCompany, useUploadLogo } from "../../api/documents";
import { ApiError } from "../../api/http";
import { Button, Checkbox, ErrorBox, Field, Input, orNull, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

type Text = Exclude<keyof CompanyInput, "small_business" | "country">;

export function CompanySettings() {
  const { data, error, isLoading } = useCompany();
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Firmendaten</h1>
        <p className="mt-1 mb-0 text-muted">
          Erscheinen auf Belegen und Briefen (Platzhalter <code>{"{mycompany_…}"}</code> und{" "}
          <code>{"{object_bank_…}"}</code>). Die Bankverbindung ist auch die Grundlage für den GiroCode.
        </p>
      </div>
      <ErrorBox message={error?.message} />
      {isLoading && <p className="text-muted">Lädt …</p>}
      {data && <CompanyEditor existing={data} />}
      {data && <LogoCard hasLogo={data.has_logo} />}
    </div>
  );
}

function CompanyEditor({ existing }: { existing: Company }) {
  const [v, setV] = useState<CompanyInput>(() => {
    const { has_logo: _l, default_small_business_note: _d, ...rest } = existing;
    return rest;
  });
  const save = useSaveCompany();
  const err = save.error instanceof ApiError ? save.error : null;
  const f = err?.fields ?? {};

  function text(key: Text, label: string, hint?: string) {
    return (
      <Field label={label} error={f[key]} hint={hint}>
        {(id) => <Input id={id} value={v[key] ?? ""} onChange={(e) => setV({ ...v, [key]: e.target.value })} />}
      </Field>
    );
  }

  function submit() {
    const body = { ...v };
    for (const k of Object.keys(body) as (keyof CompanyInput)[]) {
      const value = body[k];
      if (typeof value === "string" && k !== "country") (body as Record<string, unknown>)[k] = orNull(value);
    }
    save.mutate(body);
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <Card>
        <CardTitle title="Anschrift und Kontakt" />
        <div className="grid gap-3 sm:grid-cols-2">
          {text("company_name", "Firmenname")}
          {text("managers", "Inhaber / Geschäftsführung")}
          {text("street", "Straße und Hausnummer")}
          {text("street2", "Adresszusatz")}
          {text("postal_code", "PLZ")}
          {text("city", "Ort")}
          {text("phone", "Telefon")}
          {text("fax", "Fax")}
          {text("email", "E-Mail")}
          {text("website", "Webseite")}
        </div>
      </Card>
      <Card>
        <CardTitle title="Steuer und Register" />
        <div className="grid gap-3 sm:grid-cols-2">
          {text("tax_number", "Steuernummer", "Platzhalter {mycompany_idprof1}")}
          {text("vat_id", "USt-IdNr.", "z. B. DE123456789")}
          {text("register_court", "Registergericht", "Nur bei Eintrag im Handelsregister")}
          {text("register_number", "Registernummer", "z. B. HRB 12345")}
        </div>
        <div className="mt-4 flex flex-col gap-3">
          <Checkbox
            label="Kleinunternehmer (§ 19 UStG): keine Umsatzsteuer ausweisen"
            checked={v.small_business}
            onChange={(e) => setV({ ...v, small_business: e.target.checked })}
          />
          {v.small_business && (
            <Field
              label="Hinweis auf Belegen"
              error={f.small_business_note}
              hint="Platzhalter {mycompany_vat_note}; leer lassen für den Standardtext"
            >
              {(id) => (
                <Textarea
                  id={id}
                  rows={2}
                  value={v.small_business_note ?? ""}
                  placeholder={existing.default_small_business_note}
                  onChange={(e) => setV({ ...v, small_business_note: e.target.value })}
                />
              )}
            </Field>
          )}
        </div>
      </Card>
      <Card>
        <CardTitle title="Bankverbindung" sub="Für Belege und den GiroCode zur Überweisung" />
        <div className="grid gap-3 sm:grid-cols-2">
          {text("bank_holder", "Kontoinhaber", "Leer = Firmenname")}
          {text("bank_name", "Bank")}
          {text("iban", "IBAN")}
          {text("bic", "BIC")}
        </div>
      </Card>
      <div className="flex items-center gap-3">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Speichern
        </Button>
        {save.isSuccess && (
          <span role="status" className="text-muted">
            Gespeichert
          </span>
        )}
      </div>
      {save.error && !Object.keys(f).length && <ErrorBox message={save.error.message} />}
    </form>
  );
}

function LogoCard({ hasLogo }: { hasLogo: boolean }) {
  const logo = useLogo(hasLogo, String(hasLogo));
  const upload = useUploadLogo();
  const remove = useDeleteLogo();
  const url = useMemo(() => (hasLogo && logo.data ? URL.createObjectURL(logo.data) : null), [hasLogo, logo.data]);
  useEffect(() => () => (url ? URL.revokeObjectURL(url) : undefined), [url]);

  return (
    <Card>
      <CardTitle
        title="Logo"
        sub="PNG oder JPEG, höchstens 2 MB. Erscheint in Vorlagen an der Stelle des Bildes mit dem Namen „logo“."
      />
      <div className="flex flex-wrap items-center gap-4">
        {url ? (
          <img src={url} alt="Firmenlogo" className="max-h-20 max-w-64 border border-line bg-text p-2" />
        ) : (
          <p className="m-0 text-muted">Kein Logo hinterlegt.</p>
        )}
        <label className="inline-flex cursor-pointer items-center gap-2 border border-line px-3 py-1.5 hover:bg-card-hover">
          <ImageUp size={16} aria-hidden="true" /> Logo hochladen
          <input
            type="file"
            accept="image/png,image/jpeg"
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) upload.mutate(file);
              e.target.value = "";
            }}
          />
        </label>
        {hasLogo && (
          <Button onClick={() => remove.mutate()} disabled={remove.isPending}>
            <Trash2 size={16} aria-hidden="true" /> Entfernen
          </Button>
        )}
      </div>
      <ErrorBox message={(upload.error instanceof ApiError && upload.error.fields.file) || upload.error?.message} />
    </Card>
  );
}
