import { formatDate, formatMoney, StatTile, YearBars } from "@auvo/core";

import { usePartySummary } from "./api";

const euro = (v: number) => formatMoney(String(v));

/** Kennzahlen „Rechnungen“ in der Übersicht der Kundenakte (seit 0.7). */
export function PartyInvoiceStats({ partyId }: { partyId: string }) {
  const summary = usePartySummary(partyId);
  if (summary.isError) return <StatTile label="Rechnungen" value="–" hint={summary.error.message} tone="warn" />;
  const s = summary.data;
  if (!s) return <StatTile label="Rechnungen" value="" hint="Lädt …" />;
  const [current, previous] = s.revenue;
  const overdue = Number(s.overdue_total) > 0;
  return (
    <>
      <StatTile
        label="Umsatz netto"
        value={formatMoney(current.net)}
        hint={previous ? `${current.year} bis heute · ${previous.year}: ${formatMoney(previous.net)}` : `${current.year}`}
      />
      <StatTile
        label="Offen"
        value={formatMoney(s.open_total)}
        hint={
          <>
            {s.open_count === 1 ? "1 Rechnung" : `${s.open_count} Rechnungen`}
            {s.blocked_count > 0 && ` · ${s.blocked_count} mit Mahnsperre`}
          </>
        }
        to={s.open_count ? `/rechnungen?kunde=${partyId}&status=open` : undefined}
      />
      <StatTile
        label="Überfällig"
        value={formatMoney(s.overdue_total)}
        hint={overdue ? `${s.overdue_count === 1 ? "1 Rechnung" : `${s.overdue_count} Rechnungen`} überfällig` : "nichts überfällig"}
        tone={overdue ? "warn" : "normal"}
        to={overdue ? `/rechnungen?kunde=${partyId}&status=overdue` : undefined}
      />
      <StatTile
        label="Zahlt typischerweise nach"
        value={s.payment_days_median == null ? "–" : `${s.payment_days_median} ${s.payment_days_median === 1 ? "Tag" : "Tagen"}`}
        hint={
          s.paid_count && s.slowest_invoice
            ? `${s.on_time_percent} % pünktlich · ${s.paid_count} bezahlte (24 Monate) · längste: ${s.slowest_invoice.days} Tage (${s.slowest_invoice.number ?? "ohne Nummer"})`
            : "keine bezahlten Rechnungen in 24 Monaten"
        }
        tone={s.on_time_percent != null && s.on_time_percent < 50 ? "warn" : "normal"}
        to={s.slowest_invoice ? `/rechnungen/${s.slowest_invoice.id}` : undefined}
      />
      <StatTile
        label="Letzte Mahnung"
        value={s.last_dunning ? formatDate(s.last_dunning.dunning_date) : "keine"}
        hint={s.last_dunning ? `${s.last_dunning.level_name}${s.last_dunning.number ? ` ${s.last_dunning.number}` : ""}` : undefined}
        to={s.last_dunning ? `/rechnungen/mahnungen/${s.last_dunning.id}` : undefined}
      />
      <StatTile label="Umsatz netto je Jahr" value="" wide>
        <YearBars
          label="Umsatz netto je Jahr"
          format={euro}
          data={s.revenue.toReversed().map((r, i, all) => ({
            label: String(r.year),
            value: Number(r.net),
            note: i === all.length - 1 ? "bis heute" : undefined,
          }))}
        />
      </StatTile>
    </>
  );
}
