import { Button, formatMoney, Select, toInput } from "@auvo/core";

import { OWED_CASES, type Invoice, type TaxCase, TAX_CASE_LABEL, TAX_CASES, type TaxCaseChange } from "./api";

/** Fall mit Satz, z. B. „Leistung aus der EU, 19 %“. */
export function taxCaseText(x: TaxCaseChange): string {
  if (!x.tax_case) return "keine Angabe";
  return TAX_CASE_LABEL[x.tax_case] + (x.case_rate ? `, ${toInput(x.case_rate)} %` : "");
}

/**
 * Umsatzsteuer einer Position mit 0 %: Wer schuldet sie? Im Entwurf und an gebuchten Belegen
 * (die Angabe gehört wie das Konto zur Buchung und bleibt änderbar).
 */
export function TaxCasePicker({
  value,
  index,
  net,
  error,
  readOnly,
  onChange,
}: {
  value: TaxCaseChange;
  index: number;
  net: number;
  error?: string;
  readOnly?: boolean;
  onChange: (change: TaxCaseChange) => void;
}) {
  const owed = !!value.tax_case && OWED_CASES.includes(value.tax_case);
  const rate = toInput(value.case_rate ?? "19");
  const tax = owed && <span className="text-muted">du schuldest {formatMoney((net * Number(rate)) / 100)}</span>;
  if (readOnly)
    return value.tax_case ? (
      <div className="flex flex-wrap items-center gap-x-2 text-[12.5px]">
        <span className="text-muted">Umsatzsteuer:</span> {taxCaseText(value)} {tax}
      </div>
    ) : null;
  return (
    <div className="flex flex-col gap-1 text-[12.5px]">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-muted">Umsatzsteuer:</span>
        <div className="min-w-0 max-w-72 flex-1 basis-44">
          <Select
            aria-label={`Position ${index + 1}: Wer schuldet die Umsatzsteuer?`}
            value={value.tax_case ?? ""}
            onChange={(e) => {
              const tax_case = (e.target.value || null) as TaxCase | null;
              const owes = !!tax_case && OWED_CASES.includes(tax_case);
              onChange({ tax_case, case_rate: owes ? rate : null });
            }}
          >
            <option value="">keine Angabe</option>
            {TAX_CASES.map((c) => (
              <option key={c} value={c}>
                {TAX_CASE_LABEL[c]}
              </option>
            ))}
          </Select>
        </div>
        {owed && (
          <div className="w-[84px]">
            <Select
              aria-label={`Position ${index + 1}: deutscher Steuersatz`}
              value={rate}
              onChange={(e) => onChange({ tax_case: value.tax_case, case_rate: e.target.value })}
            >
              <option value="19">19 %</option>
              <option value="7">7 %</option>
            </Select>
          </div>
        )}
        {tax}
      </div>
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}

/** Vorschlag für alle Positionen mit 0 % ohne Angabe. */
export function TaxCaseHint({
  suggestion,
  disabled,
  onAccept,
}: {
  suggestion: NonNullable<Invoice["tax_case_suggestion"]>;
  disabled?: boolean;
  onAccept: () => void;
}) {
  return (
    <div role="status" className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 border border-line bg-head px-3.5 py-2.5 text-[13px]">
      <span className="min-w-0 flex-1 basis-64">
        Positionen ohne Umsatzsteuer. Vorschlag: <strong>{taxCaseText(suggestion)}</strong>
        <span className="text-muted"> ({suggestion.reason})</span>
      </span>
      <Button type="button" disabled={disabled} onClick={onAccept}>
        Vorschlag übernehmen
      </Button>
    </div>
  );
}
