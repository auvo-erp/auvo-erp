import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useFieldDefinitions } from "../../api/fields";
import { ApiError } from "../../api/http";
import {
  INVOICE_FORMAT_LABEL,
  type InvoiceFormat,
  KIND_LABEL,
  type Party,
  type PartyInput,
  partyList,
  type PartyKind,
  useCreateParty,
  useParty,
  useUpdateParty,
} from "../../api/parties";
import { Button, Checkbox, ErrorBox, Field, Input, orNull, Segmented, Select, Textarea } from "../../components/form";
import { type CustomEdits, CustomFieldCards, CustomFieldGrid, customPayload } from "../../components/CustomFields";
import { Card, CardTitle } from "../../components/ui";
import { BankAccountsCard } from "./BankAccountsCard";

type FormState = {
  kind: PartyKind;
  number: string;
  company_name: string;
  legal_form: string;
  salutation: string;
  first_name: string;
  last_name: string;
  is_customer: boolean;
  is_supplier: boolean;
  is_prospect: boolean;
  no_marketing: boolean;
  reverse_charge: boolean;
  email: string;
  phone: string;
  website: string;
  vat_id: string;
  tax_number: string;
  leitweg_id: string;
  invoice_email: string;
  invoice_format: InvoiceFormat;
  payment_terms_days: string;
  skonto_percent: string;
  skonto_days: string;
  tags: string;
  notes: string;
  // nur beim Anlegen
  street: string;
  street2: string;
  postal_code: string;
  city: string;
  country: string;
  contact_first_name: string;
  contact_last_name: string;
  contact_email: string;
  contact_phone: string;
  iban: string;
  bic: string;
  bank_holder: string;
};

const EMPTY: FormState = {
  kind: "company",
  number: "",
  company_name: "",
  legal_form: "",
  salutation: "",
  first_name: "",
  last_name: "",
  is_customer: true,
  is_supplier: false,
  is_prospect: false,
  no_marketing: false,
  reverse_charge: false,
  email: "",
  phone: "",
  website: "",
  vat_id: "",
  tax_number: "",
  leitweg_id: "",
  invoice_email: "",
  invoice_format: "standard",
  payment_terms_days: "14",
  skonto_percent: "",
  skonto_days: "",
  tags: "",
  notes: "",
  street: "",
  street2: "",
  postal_code: "",
  city: "",
  country: "DE",
  contact_first_name: "",
  contact_last_name: "",
  contact_email: "",
  contact_phone: "",
  iban: "",
  bic: "",
  bank_holder: "",
};

function fromParty(p: Party): FormState {
  return {
    ...EMPTY,
    kind: p.kind,
    number: p.number,
    company_name: p.company_name ?? "",
    legal_form: p.legal_form ?? "",
    salutation: p.salutation ?? "",
    first_name: p.first_name ?? "",
    last_name: p.last_name ?? "",
    is_customer: p.is_customer,
    is_supplier: p.is_supplier,
    is_prospect: p.is_prospect,
    no_marketing: p.no_marketing ?? false,
    reverse_charge: p.reverse_charge ?? false,
    email: p.email ?? "",
    phone: p.phone ?? "",
    website: p.website ?? "",
    vat_id: p.vat_id ?? "",
    tax_number: p.tax_number ?? "",
    leitweg_id: p.leitweg_id ?? "",
    invoice_email: p.invoice_email ?? "",
    invoice_format: p.invoice_format,
    payment_terms_days: String(p.payment_terms_days),
    skonto_percent: p.skonto_percent ? p.skonto_percent.replace(".", ",") : "",
    skonto_days: p.skonto_days == null ? "" : String(p.skonto_days),
    tags: p.tags.join(", "),
    notes: p.notes ?? "",
  };
}

export function PartyForm() {
  const { id } = useParams();
  const editing = !!id;
  const party = useParty(id);

  if (editing && party.isLoading) return <p className="text-muted">Lädt …</p>;
  if (editing && party.isError) return <ErrorBox message={party.error.message} />;
  // Formular erst mit geladenen Daten; key: anderer Kunde = neues Formular
  return <PartyEditor key={id ?? "neu"} existing={editing ? party.data : undefined} />;
}

function PartyEditor({ existing }: { existing: Party | undefined }) {
  const editing = existing !== undefined;
  const id = existing?.id;
  const navigate = useNavigate();
  const create = useCreateParty();
  const update = useUpdateParty(id ?? "");

  // „Neu“ aus der Lieferantenliste: gleich als Lieferant
  const asSupplier = useSearchParams()[0].get("rolle") === "lieferant";
  const [f, setF] = useState<FormState>(() =>
    existing ? fromParty(existing) : asSupplier ? { ...EMPTY, is_customer: false, is_supplier: true } : EMPTY,
  );
  const list = editing ? partyList(existing) : asSupplier ? partyList({ is_customer: false, is_supplier: true, is_prospect: false }) : partyList();
  // Eigene Felder: nur geänderte Werte, der Rest kommt aus dem Datensatz bzw. den Standardwerten
  const partyFields = useFieldDefinitions("party");
  const contactFields = useFieldDefinitions("contact");
  const [customEdits, setCustomEdits] = useState<CustomEdits>({});
  const [contactEdits, setContactEdits] = useState<CustomEdits>({});

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setF((s) => ({ ...s, [key]: value }));
  const text = (key: keyof FormState) => ({
    value: f[key] as string,
    onChange: (e: { target: { value: string } }) => set(key, e.target.value as never),
  });

  const mutation = editing ? update : create;
  const err = mutation.error instanceof ApiError ? mutation.error : null;
  const fieldError = (key: string) => err?.fields[key];

  const isCompany = f.kind !== "person";

  function payload(): PartyInput {
    const base: PartyInput = {
      kind: f.kind,
      company_name: isCompany ? orNull(f.company_name) : null,
      legal_form: f.kind === "company" ? orNull(f.legal_form) : null,
      salutation: f.kind === "company" ? null : orNull(f.salutation),
      first_name: f.kind === "company" ? null : orNull(f.first_name),
      last_name: f.kind === "company" ? null : orNull(f.last_name),
      is_customer: f.is_customer,
      is_supplier: f.is_supplier,
      is_prospect: f.is_prospect,
      no_marketing: f.no_marketing,
      reverse_charge: f.kind !== "person" && f.reverse_charge,
      email: orNull(f.email),
      phone: orNull(f.phone),
      website: orNull(f.website),
      vat_id: orNull(f.vat_id),
      tax_number: orNull(f.tax_number),
      leitweg_id: orNull(f.leitweg_id),
      invoice_email: orNull(f.invoice_email),
      invoice_format: f.invoice_format,
      payment_terms_days: Number(f.payment_terms_days || 0),
      skonto_percent: orNull(f.skonto_percent.replace(",", ".")),
      skonto_days: f.skonto_days.trim() ? Number(f.skonto_days) : null,
      tags: f.tags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
      notes: orNull(f.notes),
      custom: customPayload(partyFields.data, customEdits, existing?.custom, !editing),
    };
    if (editing) return base;

    return {
      ...base,
      number: orNull(f.number),
      addresses: f.street.trim()
        ? [
            {
              kind: "billing",
              street: f.street.trim(),
              street2: orNull(f.street2),
              postal_code: f.postal_code.trim(),
              city: f.city.trim(),
              country: f.country.trim().toUpperCase() || "DE",
              is_default: true,
            },
          ]
        : [],
      contacts:
        isCompany && f.contact_last_name.trim()
          ? [
              {
                salutation: null,
                first_name: orNull(f.contact_first_name),
                last_name: f.contact_last_name.trim(),
                position: null,
                department: null,
                email: orNull(f.contact_email),
                phone: orNull(f.contact_phone),
                mobile: null,
                is_primary: true,
                notes: null,
                custom: customPayload(contactFields.data, contactEdits, undefined, true),
              },
            ]
          : [],
      bank_accounts: f.iban.trim() ? [{ iban: f.iban.trim(), bic: orNull(f.bic), holder: orNull(f.bank_holder), note: null }] : [],
    };
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const party = editing ? await update.mutateAsync(payload()) : await create.mutateAsync(payload());
      navigate(`/kunden/${party.id}`);
    } catch {
      // Fehler wird über mutation.error angezeigt
    }
  }


  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-[12.5px] text-muted">
            <Link to={list.to} className="text-muted no-underline hover:text-text">
              {list.label}
            </Link>{" "}
            / {editing ? existing?.display_name : "Neu"}
          </div>
          <h1 className="mt-1 mb-0 text-xl font-semibold tracking-tight">
            {editing ? `${existing?.number} bearbeiten` : "Neuen Kontakt anlegen"}
          </h1>
        </div>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={() => navigate(editing ? `/kunden/${id}` : list.to)}>
            Abbrechen
          </Button>
          <Button variant="primary" type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Speichert …" : "Speichern"}
          </Button>
        </div>
      </div>

      <ErrorBox message={err?.message ?? (mutation.error ? String(mutation.error.message) : null)} />

      <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <CardTitle title="Art und Name" />
            <Segmented
              label="Art"
              value={f.kind}
              onChange={(v) => set("kind", v)}
              options={(Object.keys(KIND_LABEL) as PartyKind[]).map((k) => ({ value: k, label: KIND_LABEL[k] }))}
            />
            {isCompany && (
              <div className="grid gap-3 sm:grid-cols-[minmax(0,3fr)_minmax(0,1fr)]">
                <Field label={f.kind === "company" ? "Firmenname *" : "Firmen- bzw. Geschäftsname *"} error={fieldError("company_name")}>
                  {(fid) => <Input id={fid} {...text("company_name")} autoFocus />}
                </Field>
                {f.kind === "company" && (
                  <Field label="Rechtsform" hint="z. B. GmbH, KG, e. K.">
                    {(fid) => <Input id={fid} {...text("legal_form")} />}
                  </Field>
                )}
              </div>
            )}
            {f.kind !== "company" && (
            <div className="grid gap-3 sm:grid-cols-[120px_minmax(0,1fr)_minmax(0,1fr)]">
              <Field label="Anrede">
                {(fid) => (
                  <Select id={fid} {...text("salutation")}>
                    <option value="">–</option>
                    <option>Frau</option>
                    <option>Herr</option>
                    <option>Divers</option>
                  </Select>
                )}
              </Field>
              <Field label={f.kind === "sole_trader" ? "Vorname Inhaber/in" : "Vorname"} error={fieldError("first_name")}>
                {(fid) => <Input id={fid} {...text("first_name")} />}
              </Field>
              <Field
                label={f.kind === "person" ? "Nachname *" : f.kind === "sole_trader" ? "Nachname Inhaber/in" : "Nachname"}
                error={fieldError("last_name")}
              >
                {(fid) => <Input id={fid} {...text("last_name")} autoFocus={f.kind === "person"} />}
              </Field>
            </div>
            )}
            <div className="flex flex-wrap gap-5">
              <Checkbox label="Kunde" checked={f.is_customer} onChange={(e) => set("is_customer", e.target.checked)} />
              <Checkbox label="Lieferant" checked={f.is_supplier} onChange={(e) => set("is_supplier", e.target.checked)} />
              <Checkbox label="Interessent" checked={f.is_prospect} onChange={(e) => set("is_prospect", e.target.checked)} />
            </div>
            <Checkbox
              label="Werbesperre: keine Werbung an diesen Kontakt"
              checked={f.no_marketing}
              onChange={(e) => set("no_marketing", e.target.checked)}
            />
          </Card>

          <Card className="flex flex-col gap-4">
            <CardTitle title="Kontakt" />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="E-Mail" error={fieldError("email")}>
                {(fid) => <Input id={fid} type="email" {...text("email")} />}
              </Field>
              <Field label="Telefon" error={fieldError("phone")}>
                {(fid) => <Input id={fid} type="tel" {...text("phone")} />}
              </Field>
              <Field label="Website" className="sm:col-span-2">
                {(fid) => <Input id={fid} type="url" placeholder="https://" {...text("website")} />}
              </Field>
            </div>
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          {!editing && (
            <Card className="flex flex-col gap-4">
              <CardTitle title="Rechnungsadresse" sub="Weitere Adressen in der Kundenakte" />
              <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                <Field label="Straße und Hausnummer" error={fieldError("addresses.0.street")}>
                  {(fid) => <Input id={fid} {...text("street")} />}
                </Field>
                <Field label="Adresszusatz">{(fid) => <Input id={fid} {...text("street2")} />}</Field>
              </div>
              <div className="grid gap-3 sm:grid-cols-[120px_minmax(0,1fr)_90px]">
                <Field label="PLZ" error={fieldError("addresses.0.postal_code") ?? fieldError("addresses.0")}>
                  {(fid) => <Input id={fid} inputMode="numeric" {...text("postal_code")} />}
                </Field>
                <Field label="Ort" error={fieldError("addresses.0.city")}>
                  {(fid) => <Input id={fid} {...text("city")} />}
                </Field>
                <Field label="Land" error={fieldError("addresses.0.country")}>
                  {(fid) => <Input id={fid} maxLength={2} {...text("country")} />}
                </Field>
              </div>
            </Card>
          )}

          {!editing && isCompany && (
            <Card className="flex flex-col gap-4">
              <CardTitle title="Hauptansprechpartner" sub="Optional, weitere in der Kundenakte" />
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Vorname">{(fid) => <Input id={fid} {...text("contact_first_name")} />}</Field>
                <Field label="Nachname" error={fieldError("contacts.0.last_name")}>
                  {(fid) => <Input id={fid} {...text("contact_last_name")} />}
                </Field>
                <Field label="E-Mail" error={fieldError("contacts.0.email")}>
                  {(fid) => <Input id={fid} type="email" {...text("contact_email")} />}
                </Field>
                <Field label="Telefon">{(fid) => <Input id={fid} type="tel" {...text("contact_phone")} />}</Field>
              </div>
              {!!contactFields.data?.length && (
                <CustomFieldGrid
                  definitions={contactFields.data}
                  edits={contactEdits}
                  base={undefined}
                  creating
                  onEdit={(key, v) => setContactEdits((s) => ({ ...s, [key]: v }))}
                  errors={err?.fields}
                  errorPrefix="contacts.0.custom"
                />
              )}
            </Card>
          )}

          <Card className="flex flex-col gap-4">
            <CardTitle title="Einordnung" />
            <Field label="Schlagwörter" hint="Mit Komma trennen, z. B. Stammkunde, Handwerk">
              {(fid) => <Input id={fid} {...text("tags")} />}
            </Field>
            <Field label="Notizen">{(fid) => <Textarea id={fid} {...text("notes")} />}</Field>
          </Card>

          {partyFields.isError && <ErrorBox message={`Eigene Felder nicht geladen: ${partyFields.error.message}`} />}
          {partyFields.data && (
            <CustomFieldCards
              definitions={partyFields.data}
              edits={customEdits}
              base={existing?.custom}
              creating={!editing}
              onEdit={(key, v) => setCustomEdits((s) => ({ ...s, [key]: v }))}
              errors={err?.fields}
            />
          )}
        </div>

        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <CardTitle title="Steuer und Rechnung" />
            {!editing && (
              <Field
                label="Kundennummer"
                hint="Leer lassen für die nächste freie Nummer (Lieferanten aus eigenem Nummernkreis)"
                error={fieldError("number")}
              >
                {(fid) => <Input id={fid} {...text("number")} />}
              </Field>
            )}
            <Field
              label="E-Mail für Rechnungen"
              hint="Rechnungen und Mahnungen gehen nur hierhin. Leer: an den Hauptansprechpartner bzw. die E-Mail oben"
              error={fieldError("invoice_email")}
            >
              {(fid) => <Input id={fid} type="email" {...text("invoice_email")} />}
            </Field>
            <Field label="USt-IdNr." hint="z. B. DE123456789" error={fieldError("vat_id")}>
              {(fid) => <Input id={fid} {...text("vat_id")} />}
            </Field>
            <Field label="Steuernummer">{(fid) => <Input id={fid} {...text("tax_number")} />}</Field>
            <Field label="Leitweg-ID" hint="Nur für Rechnungen an Behörden">
              {(fid) => <Input id={fid} {...text("leitweg_id")} />}
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Rechnungsformat" hint="„Standard“ folgt den Einstellungen der Rechnungen">
                {(fid) => (
                  <Select id={fid} {...text("invoice_format")}>
                    {(Object.keys(INVOICE_FORMAT_LABEL) as InvoiceFormat[]).map((k) => (
                      <option key={k} value={k}>
                        {INVOICE_FORMAT_LABEL[k]}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Zahlungsziel (Tage)" error={fieldError("payment_terms_days")}>
                {(fid) => <Input id={fid} type="number" min={0} max={365} {...text("payment_terms_days")} />}
              </Field>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Skonto (%)" error={fieldError("skonto_percent")} hint="Leer: Standard der Rechnungen">
                {(fid) => <Input id={fid} inputMode="decimal" placeholder="z. B. 2" {...text("skonto_percent")} />}
              </Field>
              <Field label="Skontofrist (Tage)" error={fieldError("skonto_days")} hint="Ab Rechnungsdatum, kürzer als das Zahlungsziel">
                {(fid) => <Input id={fid} type="number" min={1} max={365} {...text("skonto_days")} />}
              </Field>
            </div>
            {f.kind !== "person" && (
              <Checkbox
                label="Schuldet die Umsatzsteuer selbst (§ 13b UStG, z. B. Bauleistungen): neue Belege ohne Umsatzsteuer"
                checked={f.reverse_charge}
                onChange={(e) => set("reverse_charge", e.target.checked)}
              />
            )}
          </Card>
          {/* Bankverbindungen (seit 0.58): beim Bearbeiten die Karte der Kundenakte (speichert
              sofort), beim Anlegen eine erste IBAN */}
          {existing ? (
            <BankAccountsCard party={existing} />
          ) : (
            <Card className="flex flex-col gap-4">
              <CardTitle title="Bankverbindung" sub="Optional, z. B. für Überweisungen an Lieferanten; weitere in der Kundenakte" />
              <Field label="IBAN" error={fieldError("bank_accounts.0.iban")}>
                {(fid) => <Input id={fid} className="font-mono" autoComplete="off" {...text("iban")} />}
              </Field>
              <div className="grid gap-3 grid-cols-[minmax(0,140px)_minmax(0,1fr)]">
                <Field label="BIC" error={fieldError("bank_accounts.0.bic")}>
                  {(fid) => <Input id={fid} maxLength={14} {...text("bic")} />}
                </Field>
                <Field label="Kontoinhaber" hint="falls abweichend" error={fieldError("bank_accounts.0.holder")}>
                  {(fid) => <Input id={fid} maxLength={140} {...text("bank_holder")} />}
                </Field>
              </div>
            </Card>
          )}
        </div>
      </div>
    </form>
  );
}
