import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { type DueInvoice, useDashboardDue } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

/** Nächste Frist einer Rechnung: Skonto, solange möglich, sonst Fälligkeit. */
function deadline(x: DueInvoice) {
  if (x.skonto_until && x.skonto_until === x.deadline) {
    return `Skonto bis ${formatDate(x.skonto_until)} (−${formatMoney(x.skonto_amount ?? "0")})`;
  }
  const d = x.days_left ?? 0;
  if (d < 0) return `${count(-d, "Tag", "Tage")} überfällig`;
  if (d === 0) return "heute fällig";
  if (d === 1) return "morgen fällig";
  return `fällig in ${d} Tagen`;
}

/** Widget „Fällige Eingangsrechnungen“: zu zahlen, überfällig, Skonto möglich und die nächsten Fristen. */
export function DueInvoicesWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const days = Math.min(Math.max(Number(config.days ?? 14) || 0, 0), 365);
  const q = useDashboardDue(limit, days);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const s = q.data;
  if (s.open_count + s.credit_count === 0) return <p className="m-0 text-muted">Keine offenen Eingangsrechnungen.</p>;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-2.5">
        <StatTile
          label="Zu zahlen"
          value={formatMoney(s.open_total)}
          hint={count(s.open_count, "Rechnung", "Rechnungen")}
          to={s.open_count ? "/eingangsrechnungen?status=open" : undefined}
        />
        <StatTile
          label="Überfällig"
          value={formatMoney(s.overdue_total)}
          hint={s.overdue_count ? count(s.overdue_count, "Rechnung", "Rechnungen") : "nichts überfällig"}
          tone={s.overdue_count ? "warn" : "normal"}
          to={s.overdue_count ? "/eingangsrechnungen?status=overdue" : undefined}
        />
        <StatTile
          label="Skonto möglich"
          value={formatMoney(s.skonto_total)}
          hint={s.skonto_count ? `Ersparnis bei ${count(s.skonto_count, "Rechnung", "Rechnungen")}` : "keine Skontofrist offen"}
          to={s.skonto_count ? "/eingangsrechnungen?status=skonto" : undefined}
        />
      </div>
      {s.credit_count > 0 && (
        <p className="m-0 text-[12.5px] text-muted">
          Dazu{" "}
          <Link to="/eingangsrechnungen?status=open&art=credit_note">
            {count(s.credit_count, "offene Gutschrift", "offene Gutschriften")}
          </Link>{" "}
          über {formatMoney(s.credit_total)}.
        </p>
      )}
      {s.items.length === 0 ? (
        <p className="m-0 text-muted">In den nächsten {count(days, "Tag", "Tagen")} ist nichts fällig.</p>
      ) : (
        <ul className="m-0 list-none p-0" aria-label="Nächste Fristen">
          {s.items.map((x) => (
            <li key={x.id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={`/eingangsrechnungen/${x.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                <span className="font-semibold">{x.supplier || "ohne Lieferant"}</span>
                {x.supplier_number && <span className="text-muted"> · {x.supplier_number}</span>}
              </Link>
              <span className="shrink-0 text-right text-[12.5px] tabular-nums">
                {formatMoney(x.open_amount)}{" "}
                <span className={(x.days_left ?? 0) < 0 ? "text-warn-text" : "text-muted"}>· {deadline(x)}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
