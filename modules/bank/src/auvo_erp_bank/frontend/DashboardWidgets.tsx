import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { type DashboardLines, lineState, useDashboardLines } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

function staleText(s: DashboardLines["stale"]) {
  return s
    .map((a) => (a.days == null ? `${a.name}: noch kein Auszug` : `${a.name}: letzter Auszug vor ${count(a.days, "Tag", "Tagen")}`))
    .join(" · ");
}

/** Widget „Bankbuchungen“: letzte Buchungen der Firma, offene und nicht kontierte. Kontostände
 *  zeigt es bewusst nicht, weil auf den Konten auch private Buchungen liegen. */
export function BankLinesWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const onlyOpen = config.only_open === true;
  const q = useDashboardLines(limit, onlyOpen);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const s = q.data;
  const konten = s.unassigned_count != null;
  return (
    <div className="flex flex-col gap-3">
      {s.stale.length > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          {staleText(s.stale)} – <Link to="/bank">Auszug einlesen</Link>
        </p>
      )}
      <div className={`grid gap-2.5 ${konten ? "grid-cols-2" : "grid-cols-1"}`}>
        <StatTile
          label="Offen"
          value={String(s.open_count)}
          hint={s.open_count ? `${count(s.open_count, "Buchung", "Buchungen")} zuzuordnen` : "alles zugeordnet"}
          tone={s.open_count ? "warn" : "normal"}
          to={s.open_count ? "/bank" : undefined}
        />
        {konten && (
          <StatTile
            label="Nicht kontiert"
            value={String(s.unassigned_count)}
            hint={s.unassigned_count ? "ohne Beleg, ohne Konto" : "alles kontiert"}
            tone={s.unassigned_count ? "warn" : "normal"}
            to={s.unassigned_count ? "/bank/erledigt?zeige=unassigned" : undefined}
          />
        )}
      </div>
      {s.items.length === 0 ? (
        <p className="m-0 text-muted">{onlyOpen ? "Keine offenen Buchungen." : "Noch keine Bankbuchungen."}</p>
      ) : (
        <ul className="m-0 list-none p-0" aria-label={onlyOpen ? "Offene Buchungen" : "Letzte Buchungen"}>
          {s.items.map((x) => (
            <li key={x.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={x.status === "open" ? "/bank" : "/bank/erledigt"} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="text-muted">{formatDate(x.booking_date)}</span> ·{" "}
                <span className="font-semibold">{x.counterparty_name ?? "ohne Namen"}</span>
                {x.remittance && <span className="text-muted"> · {x.remittance}</span>}
              </Link>
              <span className="shrink-0 text-right text-[12.5px] tabular-nums">
                <span className={x.amount.startsWith("-") ? "" : "text-good-text"}>{formatMoney(x.amount)}</span>{" "}
                <span className={x.status === "open" ? "text-warn-text" : "text-muted"}>· {lineState(x)}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
