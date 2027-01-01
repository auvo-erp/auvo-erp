import { Button, Field, Input, Select } from "../components/form";
import { Card, CardTitle } from "../components/ui";

/** Beleg ohne deutsche Umsatzsteuer, gleiche Schlüssel wie im Backend (`documents/tax_case.py`). */
export type TaxCase = "eu" | "export" | "reverse" | "exempt";

const LABEL: Record<TaxCase, string> = {
  eu: "Ohne USt.: Unternehmen in der EU",
  export: "Ohne USt.: Drittland (außerhalb der EU)",
  reverse: "Ohne USt.: Kunde schuldet sie (§ 13b UStG)",
  exempt: "Ohne USt.: steuerfrei aus anderem Grund",
};

const HINT: Record<TaxCase, string> = {
  eu: "Nur mit gültiger USt-IdNr. des Kunden. Waren müssen in ein anderes EU-Land gehen (Nachweis aufheben). Rechnung bis zum 15. des Folgemonats stellen.",
  export:
    "Waren müssen die EU verlassen (Ausfuhrnachweis aufheben). Leistungen an Unternehmen; für Privatkunden gelten oft andere Regeln.",
  reverse: "Nur an Unternehmen und nur für Leistungen aus § 13b Abs. 2 UStG, z. B. Bauleistungen an Bauunternehmen.",
  exempt: "Der Grund steht auf dem Beleg, z. B. „Steuerfrei nach § 4 Nr. 21 UStG“.",
};

const EU = new Set("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split(" "));

/** Angaben des Kunden aus `/api/parties/{id}`, soweit sie für die Umsatzsteuer zählen. */
export type TaxParty = {
  kind?: string;
  vat_id?: string | null;
  reverse_charge?: boolean;
  addresses?: { kind: string; country: string; is_default?: boolean }[];
  /** Prüfung der USt-IdNr. beim BZSt (seit 0.98); null: noch nicht geprüft */
  vat_check?: { valid: boolean; message: string } | null;
};

/** Vorschlag nach Land, USt-IdNr. und Kennzeichen des Kunden; null: mit Umsatzsteuer. */
export function partyTaxCase(party: TaxParty | undefined): TaxCase | null {
  if (!party) return null;
  if (party.reverse_charge) return "reverse";
  const billing = (party.addresses ?? []).filter((a) => a.kind === "billing");
  const country = (billing.find((a) => a.is_default) ?? billing[0])?.country?.toUpperCase() ?? "DE";
  if (!EU.has(country)) return "export";
  if (country !== "DE" && party.vat_id && !party.vat_id.toUpperCase().startsWith("DE")) return "eu";
  return null;
}

/** Darstellung der Positionen (`LinesEditor`): Ware/Leistung zählt nur bei EU und Drittland. */
export function untaxedMode(taxCase: TaxCase | null): "plain" | "supply" | null {
  if (!taxCase) return null;
  return taxCase === "eu" || taxCase === "export" ? "supply" : "plain";
}

type Props = {
  value: TaxCase | null;
  reason: string;
  onChange: (value: TaxCase | null, reason: string) => void;
  party: TaxParty | undefined;
  errors: Record<string, string>;
  readOnly: boolean;
};

/** Karte „Umsatzsteuer“ im Beleg. Vorgeschlagen wird nur, umgestellt immer von Hand. */
export function TaxCaseCard({ value, reason, onChange, party, errors, readOnly }: Props) {
  const suggested = partyTaxCase(party);
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Umsatzsteuer" />
      <div className="grid items-start gap-3 md:grid-cols-2">
        <Field label="Berechnung" error={errors.tax_case} hint={value ? HINT[value] : undefined}>
          {(id) => (
            <Select
              id={id}
              value={value ?? ""}
              disabled={readOnly}
              onChange={(e) => onChange((e.target.value || null) as TaxCase | null, reason)}
            >
              <option value="">Mit Umsatzsteuer (Satz je Position)</option>
              {(Object.keys(LABEL) as TaxCase[]).map((k) => (
                <option key={k} value={k}>
                  {LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {value === "exempt" && (
          <Field label="Grund der Steuerbefreiung" error={errors.tax_reason}>
            {(id) => (
              <Input
                id={id}
                value={reason}
                maxLength={200}
                disabled={readOnly}
                onChange={(e) => onChange(value, e.target.value)}
              />
            )}
          </Field>
        )}
      </div>
      {value === "eu" && party && !party.vat_id && (
        <p className="m-0 text-warn-text">Beim Kunden fehlt die USt-IdNr. Ohne sie lässt sich die Rechnung nicht festschreiben.</p>
      )}
      {!readOnly && value === "eu" && party?.vat_id && party.vat_check === null && (
        <p className="m-0 text-muted">Die USt-IdNr. {party.vat_id} ist noch nicht geprüft. Das geht beim Kunden unter „Steuer und Rechnung“.</p>
      )}
      {!readOnly && value === "eu" && party?.vat_check?.valid === false && (
        <p className="m-0 text-warn-text">
          Die Prüfung der USt-IdNr. {party.vat_id} ergab: {party.vat_check.message}. Ohne gültige USt-IdNr. fällt deutsche Umsatzsteuer an.
        </p>
      )}
      {!readOnly && !value && suggested && (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-muted">Nach den Kundendaten passt:</span>
          <Button onClick={() => onChange(suggested, reason)}>{LABEL[suggested]}</Button>
        </div>
      )}
    </Card>
  );
}
