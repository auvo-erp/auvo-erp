import { formatMoney, StatTile, YearBars } from "@auvo/core";

import { usePartySummary } from "./api";

const euro = (v: number) => formatMoney(String(v));

/** Kennzahlen „Einkauf“ in der Übersicht der Kundenakte; ohne Eingangsrechnungen keine Kacheln. */
export function PartyStats({ partyId }: { partyId: string }) {
  const summary = usePartySummary(partyId);
  if (summary.isError) return <StatTile label="Einkauf" value="–" hint={summary.error.message} tone="warn" />;
  const s = summary.data;
  if (!s || s.count === 0) return null;
  const [current, previous] = s.years.toReversed();
  const overdue = Number(s.overdue_total) > 0;
  return (
    <>
      <StatTile
        label="Einkauf netto"
        value={formatMoney(current.net)}
        hint={previous ? `${current.year} bis heute · ${previous.year}: ${formatMoney(previous.net)}` : `${current.year}`}
      />
      <StatTile
        label="Zu zahlen"
        value={formatMoney(s.open_total)}
        hint={overdue ? `davon überfällig ${formatMoney(s.overdue_total)}` : "nichts überfällig"}
        tone={overdue ? "warn" : "normal"}
        to={Number(s.open_total) > 0 ? `/eingangsrechnungen?lieferant=${partyId}&status=open` : undefined}
      />
      <StatTile label="Einkauf netto je Jahr" value="" wide>
        <YearBars
          label="Einkauf netto je Jahr"
          format={euro}
          data={s.years.map((r, i, all) => ({
            label: String(r.year),
            value: Number(r.net),
            note: i === all.length - 1 ? "bis heute" : undefined,
          }))}
        />
      </StatTile>
    </>
  );
}
