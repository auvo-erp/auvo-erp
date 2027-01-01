import { Card, CardTitle, ErrorBox, formatMoney, formatSignedMoney, Link, StatTile, useCan } from "@auvo/core";

import { type OrderTimes, useOrderTimes } from "./api";
import { formatMinutes } from "./time";

/** Was der Auftrag bringt: Auftragswert − Material − Arbeitszeit. */
export function ResultCard({ id }: { id: string }) {
  const canOrders = useCan("auftraege.read");
  const q = useOrderTimes(id);
  if (!canOrders || q.isLoading) return null;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Nicht verfügbar"} />;
  return <ResultView data={q.data} />;
}

function ResultView({ data: d }: { data: OrderTimes }) {
  const canSettings = useCan("system.modules");
  const loss = d.profit !== null && Number(d.profit) < 0;
  const rows: { label: string; value: string }[] = [
    { label: `Auftragswert ${d.gross ? "brutto" : "netto"}`, value: formatMoney(d.value) },
    ...(d.material !== null
      ? [{ label: `Material${d.material_estimated ? ", teils geschätzt" : ""}`, value: `− ${formatMoney(d.material)}` }]
      : []),
    ...(d.labor !== null && d.minutes > 0 ? [{ label: `Arbeitszeit ${formatMinutes(d.minutes)}`, value: `− ${formatMoney(d.labor)}` }] : []),
  ];
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Gewinn oder Verlust" sub="Auftragswert abzüglich Material und Arbeitszeit. Nur zur Kalkulation, nicht für die Buchhaltung." />
      {d.minutes === 0 ? (
        <p className="m-0 text-muted">Noch keine Zeiten erfasst. Starte die Stoppuhr im Tab „Zeiten“ oder trag die Zeit dort nach.</p>
      ) : (
        <>
          <div className="grid gap-2.5 sm:grid-cols-3">
            <StatTile label="Arbeitszeit" value={formatMinutes(d.minutes)} hint={d.planned ? `geplant ${formatMinutes(d.planned)}` : undefined} />
            <StatTile
              label={loss ? "Verlust" : "Gewinn"}
              value={d.profit === null ? "–" : formatSignedMoney(d.profit)}
              tone={loss ? "warn" : "normal"}
              hint={d.profit === null ? "Stundensatz fehlt" : undefined}
            />
            <StatTile
              label="Je Stunde übrig"
              value={d.per_hour === null ? "–" : formatMoney(d.per_hour)}
              hint={d.hourly_rate ? `dein Satz ${formatMoney(d.hourly_rate)}` : undefined}
            />
          </div>
          <dl className="m-0 flex flex-col text-[13px]">
            {rows.map((r) => (
              <div key={r.label} className="flex justify-between gap-3 border-t border-line-soft py-1.5">
                <dt>{r.label}</dt>
                <dd className="m-0 tabular-nums">{r.value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      {d.missing_prices > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          Bei {d.missing_prices === 1 ? "1 Material" : `${d.missing_prices} Materialien`} fehlt der Preis, das zählt hier nicht mit.
        </p>
      )}
      {d.material === null && (
        <p className="m-0 text-[12.5px] text-muted">Material ist nicht abgezogen: Dafür braucht es das Modul „Bestellungen“ und das Recht dazu.</p>
      )}
      {!d.hourly_rate && (
        <p className="m-0 text-[12.5px] text-warn-text">
          Für Gewinn oder Verlust fehlt dein Stundensatz.{" "}
          {canSettings ? <Link to="/system/module/zeiten">Stundensatz eintragen</Link> : "Er steht in den Einstellungen des Moduls „Zeiten“."}
        </p>
      )}
    </Card>
  );
}
