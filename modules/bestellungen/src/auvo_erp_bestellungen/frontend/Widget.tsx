import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { useDashboard } from "./api";

/** Widget „Bestellungen“: offene Lieferungen, überfällige zuerst. */
export function OrdersWidget({ config }: WidgetProps) {
  const q = useDashboard(Math.min(Math.max(Number(config.limit) || 5, 1), 20));
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.error || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const d = q.data;
  if (d.open_count + d.draft_count === 0) return <p className="m-0 text-muted">Keine offenen Bestellungen.</p>;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2.5">
        <StatTile
          label="Unterwegs"
          value={String(d.open_count)}
          hint={d.overdue_count ? `${d.overdue_count} überfällig` : `${formatMoney(d.open_net)} netto`}
          tone={d.overdue_count ? "warn" : "normal"}
          to={d.open_count ? `/bestellungen?status=${d.overdue_count ? "overdue" : "open"}` : undefined}
        />
        <StatTile
          label="Entwürfe"
          value={String(d.draft_count)}
          hint={d.draft_count ? "noch nicht bestellt" : "nichts offen"}
          to={d.draft_count ? "/bestellungen?status=draft" : undefined}
        />
      </div>
      {d.items.length > 0 && (
        <ul className="m-0 list-none p-0" aria-label="Offene Lieferungen">
          {d.items.map((o) => (
            <li key={o.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={`/bestellungen/${o.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="font-semibold">{o.number}</span> · {o.party_name}
              </Link>
              <span className={`shrink-0 text-[12.5px] ${o.overdue ? "text-warn-text" : "text-muted"}`}>
                {o.expected_date ? `${o.overdue ? "überfällig seit" : "erwartet"} ${formatDate(o.expected_date)}` : "ohne Termin"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
