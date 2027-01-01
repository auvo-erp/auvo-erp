import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { acceptanceRate, useDashboardQuotes } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

/** Widget „Offene Angebote“: Summen, Annahmequote und die Angebote, die zuerst ablaufen. */
export function OpenQuotesWidget({ config, w }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const includeExpired = config.include_expired !== false;
  const q = useDashboardQuotes(limit, includeExpired);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const s = q.data;
  const rate = acceptanceRate(s);
  if (s.open_count + s.expired_count === 0) {
    return (
      <p className="m-0 text-muted">
        Keine offenen Angebote.
        {rate !== null && ` Annahmequote 12 Monate: ${rate} %.`}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <div className={`grid gap-2.5 ${w >= 6 ? "grid-cols-3" : "grid-cols-2"}`}>
        <StatTile
          label="Offen"
          value={formatMoney(s.open_net)}
          hint={`${count(s.open_count, "Angebot", "Angebote")}, netto`}
          to={s.open_count ? "/angebote?status=open" : undefined}
        />
        <StatTile
          label="Abgelaufen"
          value={String(s.expired_count)}
          hint={s.expired_count ? "zum Nachfassen" : "keine"}
          tone={s.expired_count ? "warn" : "normal"}
          to={s.expired_count ? "/angebote?status=expired" : undefined}
        />
        {w >= 6 && (
          <StatTile
            label="Annahmequote 12 Monate"
            value={rate === null ? "–" : `${rate} %`}
            hint={rate === null ? "nichts entschieden" : `${s.accepted_count} von ${s.accepted_count + s.declined_count}`}
          />
        )}
      </div>
      {s.items.length > 0 && (
        <ul className="m-0 list-none p-0" aria-label="Laufen zuerst ab">
          {s.items.map((x) => (
            <li key={x.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={`/angebote/${x.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="font-semibold">{x.number ?? "ohne Nummer"}</span> · {x.party_name}
                {x.subject && <span className="text-muted"> · {x.subject}</span>}
              </Link>
              <span className="shrink-0 text-right text-[12.5px] tabular-nums">
                {formatMoney(x.total_net)}{" "}
                <span className={x.days_left < 0 ? "text-warn-text" : "text-muted"}>
                  {x.days_left < 0
                    ? `· abgelaufen seit ${count(-x.days_left, "Tag", "Tagen")}`
                    : `· gültig bis ${formatDate(x.valid_until)}`}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
