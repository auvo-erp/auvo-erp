import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { type DashboardList, type DashboardOrders, useDashboardOrders } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

function when(x: DashboardOrders["items"][number], list: DashboardList) {
  if (list === "uninvoiced") return x.done_on ? `· erledigt ${formatDate(x.done_on)}` : "";
  if (x.days_to_delivery == null) return "· ohne Liefertermin";
  if (x.days_to_delivery < 0) return `· ${count(-x.days_to_delivery, "Tag", "Tage")} verspätet`;
  return `· Liefertermin ${formatDate(x.delivery_date!)}`;
}

/** Widget „Aufträge“: in Arbeit, verspätet, nicht abgerechnet und eine wählbare Liste. */
export function OrdersWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const list: DashboardList = config.list === "delivery" ? "delivery" : "uninvoiced";
  const q = useDashboardOrders(limit, list);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const s = q.data;
  if (s.active_count + s.uninvoiced_count === 0) {
    return <p className="m-0 text-muted">Keine laufenden oder offenen Aufträge.</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2.5">
        <StatTile
          label="In Arbeit"
          value={formatMoney(s.active_net)}
          hint={
            s.late_count
              ? `${count(s.active_count, "Auftrag", "Aufträge")} · ${s.late_count} verspätet`
              : `${count(s.active_count, "Auftrag", "Aufträge")}, netto`
          }
          tone={s.late_count ? "warn" : "normal"}
          to={s.active_count ? "/auftraege?status=active" : undefined}
        />
        <StatTile
          label="Nicht abgerechnet"
          value={formatMoney(s.uninvoiced_net)}
          hint={s.uninvoiced_count ? `${count(s.uninvoiced_count, "Auftrag", "Aufträge")} erledigt, ohne Rechnung` : "alles abgerechnet"}
          tone={s.uninvoiced_count ? "warn" : "normal"}
          to={s.uninvoiced_count ? "/auftraege?status=uninvoiced" : undefined}
        />
      </div>
      {s.items.length > 0 && (
        <ul className="m-0 list-none p-0" aria-label={list === "delivery" ? "Nächste Liefertermine" : "Nicht abgerechnet"}>
          {s.items.map((x) => (
            <li key={x.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={`/auftraege/${x.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="font-semibold">{x.number ?? "ohne Nummer"}</span> · {x.party_name}
                {x.subject && <span className="text-muted"> · {x.subject}</span>}
              </Link>
              <span className="shrink-0 text-right text-[12.5px] tabular-nums">
                {formatMoney(x.total_net)}{" "}
                <span className={(x.days_to_delivery ?? 0) < 0 && list === "delivery" ? "text-warn-text" : "text-muted"}>
                  {when(x, list)}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
