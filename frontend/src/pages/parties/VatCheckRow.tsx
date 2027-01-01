import { type Party, useCheckVatId, type VatMatch } from "../../api/parties";
import { useDialog } from "../../components/dialog";
import { Badge } from "../../components/feedback";
import { Button, ErrorBox } from "../../components/form";
import { formatDate } from "../../lines/calc";

const EU = /^(AT|BE|BG|CY|CZ|DK|EE|EL|ES|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK|XI)/;
const MATCH: Record<Exclude<VatMatch, null>, string> = {
  A: "stimmt",
  B: "stimmt nicht",
  C: "nicht angefragt",
  D: "teilt das Land nicht mit",
};

/** USt-IdNr. aus einem anderen EU-Land beim Bundeszentralamt für Steuern prüfen (seit 0.98). */
export function VatCheckRow({ party, canWrite }: { party: Party; canWrite: boolean }) {
  const check = useCheckVatId(party.id);
  const dialog = useDialog();
  if (!party.vat_id || !EU.test(party.vat_id)) return null;
  const last = party.vat_check;
  const results: [string, VatMatch][] = last
    ? [
        ["Name", last.name_result],
        ["Straße", last.street_result],
        ["PLZ", last.postal_code_result],
        ["Ort", last.city_result],
      ]
    : [];
  const shown = results.filter(([, r]) => r && r !== "C");
  return (
    <div className="mt-3 flex flex-col gap-2 border-t border-line-soft pt-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {last ? (
          <>
            <Badge tone={last.valid ? "good" : "warn"}>{last.valid ? "USt-IdNr. gültig" : "USt-IdNr. ungültig"}</Badge>
            <span className="text-muted">geprüft am {formatDate(last.checked_at)}</span>
          </>
        ) : (
          <span className="text-muted">USt-IdNr. noch nicht geprüft.</span>
        )}
        {canWrite && (
          <Button
            className="ml-auto"
            disabled={check.isPending}
            onClick={async () => {
              const ok = await dialog.confirm({
                title: "USt-IdNr. beim Bundeszentralamt für Steuern prüfen?",
                message: `Übertragen werden deine eigene USt-IdNr., ${party.vat_id} sowie Name und Rechnungsadresse von ${party.display_name}. Das Ergebnis bleibt mit Datum beim Kunden gespeichert.`,
                confirmLabel: "Prüfen",
              });
              if (ok) check.mutate();
            }}
          >
            {check.isPending ? "Prüft …" : last ? "Erneut prüfen" : "Jetzt prüfen"}
          </Button>
        )}
      </div>
      {last && last.message !== "gültig" && <p className={`m-0 ${last.valid ? "text-muted" : "text-warn-text"}`}>{last.message}</p>}
      {shown.length > 0 && (
        <ul className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-muted">
          {shown.map(([label, r]) => (
            <li key={label} className={r === "B" ? "text-warn-text" : ""}>
              {label}: {MATCH[r!]}
            </li>
          ))}
        </ul>
      )}
      <ErrorBox message={check.error?.message} />
    </div>
  );
}
