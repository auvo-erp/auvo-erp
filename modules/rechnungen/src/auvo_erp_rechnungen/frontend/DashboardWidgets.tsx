import { formatDate, formatMoney, Link, StatTile, type WidgetProps, YearBars } from "@auvo/core";

import { changePercent, type RevenuePeriod, today, useDashboardOpen, useDashboardRevenue, useProposals } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);
const MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const PERIOD_LABEL: Record<RevenuePeriod, string> = {
  month: "Laufender Monat",
  quarter: "Laufendes Quartal",
  year: "Laufendes Jahr",
  "12m": "Letzte 12 Monate",
};

function Loading() {
  return <p className="m-0 text-muted">Lädt …</p>;
}
function Failed({ message }: { message: string }) {
  return <p className="m-0 text-warn-text">Nicht verfügbar: {message}</p>;
}

/** Widget „Offene Rechnungen“: Summen und die am längsten fälligen Rechnungen. */
export function OpenInvoicesWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const overdueOnly = config.overdue_only !== false;
  const q = useDashboardOpen(limit, overdueOnly);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <Failed message={q.error?.message ?? "keine Daten"} />;
  const s = q.data;
  if (s.open_count === 0) return <p className="m-0 text-muted">Keine offenen Rechnungen.</p>;
  const overdue = s.overdue_count > 0;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2.5">
        <StatTile
          label="Offen"
          value={formatMoney(s.open_total)}
          hint={count(s.open_count, "Rechnung", "Rechnungen")}
          to="/rechnungen?status=open"
        />
        <StatTile
          label="Überfällig"
          value={formatMoney(s.overdue_total)}
          hint={overdue ? `${count(s.overdue_count, "Rechnung", "Rechnungen")} überfällig` : "nichts überfällig"}
          tone={overdue ? "warn" : "normal"}
          to={overdue ? "/rechnungen?status=overdue" : undefined}
        />
      </div>
      {s.items.length > 0 && (
        <ul className="m-0 list-none p-0" aria-label={overdueOnly ? "Am längsten überfällig" : "Als Nächstes fällig"}>
          {s.items.map((x) => (
            <li key={x.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={`/rechnungen/${x.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="font-semibold">{x.number ?? "ohne Nummer"}</span> · {x.party_name}
              </Link>
              <span className="shrink-0 text-right text-[12.5px] tabular-nums">
                {formatMoney(x.rest)}{" "}
                <span className={x.days_overdue > 0 ? "text-warn-text" : "text-muted"}>
                  {x.days_overdue > 0
                    ? `· ${count(x.days_overdue, "Tag", "Tage")} überfällig`
                    : `· fällig ${formatDate(x.due_date)}`}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Widget „Umsatz“: netto nach Rechnungsdatum im Zeitraum, Vergleich zum Vorjahr, Monate. */
export function RevenueWidget({ config, h }: WidgetProps) {
  const period = (config.period as RevenuePeriod) in PERIOD_LABEL ? (config.period as RevenuePeriod) : "year";
  const q = useDashboardRevenue(period);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <Failed message={q.error?.message ?? "keine Daten"} />;
  const s = q.data;
  const change = changePercent(s.net, s.previous_net);
  const vs = `Vorjahr: ${formatMoney(s.previous_net)}`;
  return (
    <div className="flex flex-col gap-2">
      <StatTile
        label={`${PERIOD_LABEL[period]} · netto`}
        value={formatMoney(s.net)}
        hint={change == null ? vs : `${change > 0 ? "+" : change < 0 ? "−" : "±"}${Math.abs(change)} % · ${vs}`}
      />
      {s.months.length > 1 && h >= 3 && (
        <YearBars
          label="Umsatz netto je Monat"
          format={(v) => formatMoney(String(v))}
          data={s.months.map((m, i) => ({
            label: `${MONTHS[m.month - 1]}${m.month === 1 || i === 0 ? ` ${m.year}` : ""}`,
            value: Number(m.net),
            note: i === s.months.length - 1 ? "bis heute" : undefined,
          }))}
        />
      )}
    </div>
  );
}

/** Widget „Mahnvorschläge“: was der Mahnlauf heute vorschlägt. */
export function DunningProposalsWidget() {
  const q = useProposals(today(), true);
  if (q.isLoading) return <Loading />;
  if (q.isError || !q.data) return <Failed message={q.error?.message ?? "keine Daten"} />;
  const groups = q.data;
  if (groups.length === 0) return <p className="m-0 text-muted">Heute ist nichts zu mahnen.</p>;
  const parties = new Set(groups.map((g) => g.party_id)).size;
  const invoices = groups.reduce((n, g) => n + g.items.length, 0);
  const total = groups.reduce((sum, g) => sum + Number(g.open_total), 0);
  return (
    <StatTile
      label="Zu mahnen"
      value={formatMoney(total.toFixed(2))}
      hint={`${count(invoices, "Rechnung", "Rechnungen")} bei ${count(parties, "Kunde", "Kunden")} · zum Mahnlauf`}
      tone="warn"
      to="/rechnungen/mahnungen"
    />
  );
}
