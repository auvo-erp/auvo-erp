import { formatMoney, StatTile } from "@auvo/core";

import { usePartyOrderSummary } from "./api";

/** Kennzahlen „Aufträge“ in der Übersicht der Kundenakte (seit 0.3). */
export function PartyOrderStats({ partyId }: { partyId: string }) {
  const summary = usePartyOrderSummary(partyId);
  if (summary.isError) return <StatTile label="Aufträge" value="–" hint={summary.error.message} tone="warn" />;
  const s = summary.data;
  if (!s) return <StatTile label="Aufträge" value="" hint="Lädt …" />;
  return (
    <>
      <StatTile
        label="Aufträge in Arbeit"
        value={formatMoney(s.active_net)}
        hint={
          <>
            {s.active_count === 1 ? "1 Auftrag" : `${s.active_count} Aufträge`}, netto
            {s.late_count > 0 && ` · ${s.late_count} Liefertermin überschritten`}
          </>
        }
        tone={s.late_count > 0 ? "warn" : "normal"}
        to={s.active_count ? `/auftraege?kunde=${partyId}` : undefined}
      />
      <StatTile
        label="Nicht abgerechnet"
        value={formatMoney(s.uninvoiced_net)}
        hint={s.uninvoiced_count ? `${s.uninvoiced_count === 1 ? "1 erledigter Auftrag" : `${s.uninvoiced_count} erledigte Aufträge`}, netto` : "alles abgerechnet"}
        tone={s.uninvoiced_count ? "warn" : "normal"}
        to={s.uninvoiced_count ? `/auftraege?status=uninvoiced&kunde=${partyId}` : undefined}
      />
    </>
  );
}
