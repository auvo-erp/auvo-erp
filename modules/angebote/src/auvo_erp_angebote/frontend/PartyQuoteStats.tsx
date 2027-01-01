import { formatDate, formatMoney, StatTile } from "@auvo/core";

import { acceptanceRate, usePartyQuoteSummary } from "./api";

/** Kennzahlen „Angebote“ in der Übersicht der Kundenakte (seit 0.4). */
export function PartyQuoteStats({ partyId }: { partyId: string }) {
  const summary = usePartyQuoteSummary(partyId);
  if (summary.isError) return <StatTile label="Angebote" value="–" hint={summary.error.message} tone="warn" />;
  const s = summary.data;
  if (!s) return <StatTile label="Angebote" value="" hint="Lädt …" />;
  const rate = acceptanceRate(s);
  return (
    <>
      <StatTile
        label="Offene Angebote"
        value={formatMoney(s.open_net)}
        hint={
          <>
            {s.open_count === 1 ? "1 Angebot" : `${s.open_count} Angebote`}, netto
            {s.expired_count > 0 && ` · ${s.expired_count} abgelaufen`}
          </>
        }
        tone={s.expired_count > 0 ? "warn" : "normal"}
        to={s.open_count ? `/angebote?kunde=${partyId}&status=open` : undefined}
      />
      <StatTile
        label="Annahmequote 12 Monate"
        value={rate === null ? "–" : `${rate} %`}
        hint={
          rate === null
            ? `seit ${formatDate(s.since)} nichts entschieden`
            : `${s.accepted_count} von ${s.accepted_count + s.declined_count} angenommen · ${formatMoney(s.accepted_net)}`
        }
      />
    </>
  );
}
