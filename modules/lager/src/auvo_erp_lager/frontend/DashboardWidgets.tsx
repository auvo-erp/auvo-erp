import { formatDate, formatMoney, Link, StatTile, type WidgetProps } from "@auvo/core";

import { formatQty, itemLink, stockState, useDashboard } from "./api";

const count = (n: number, one: string, many: string) => (n === 1 ? `1 ${one}` : `${n} ${many}`);

/** Widget „Lager“: unter Mindestbestand, negativ, Lagerwert, Artikel mit der größten Lücke und letzte Wareneingänge. */
export function StockWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.limit) || 5, 1), 20);
  const q = useDashboard(limit);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const { summary: s, below, receipts } = q.data;
  if (s.tracked_count === 0) return <p className="m-0 text-muted">Noch keine Produkte im Lager.</p>;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-2.5">
        <StatTile
          label="Unter Mindestbestand"
          value={String(s.below_count)}
          hint={s.below_count ? "nachbestellen" : "alles da"}
          tone={s.below_count ? "warn" : "normal"}
          to={s.below_count ? "/lager/nachbestellen" : undefined}
        />
        <StatTile
          label="Negativ"
          value={String(s.negative_count)}
          hint={s.negative_count ? "Bestand prüfen" : "keiner"}
          tone={s.negative_count ? "warn" : "normal"}
          to={s.negative_count ? "/lager?filter=negative" : undefined}
        />
        <StatTile
          label="Lagerwert"
          value={formatMoney(s.value)}
          hint={s.without_price ? `${count(s.without_price, "Artikel", "Artikel")} ohne Preis` : "Einkauf netto"}
          to="/lager"
        />
      </div>
      {below.length > 0 && (
        <ul className="m-0 list-none p-0" aria-label="Unter Mindestbestand">
          {below.map((x) => (
            <li key={x.item_id} className="flex items-baseline justify-between gap-3 border-b border-line-soft py-1.5 last:border-0">
              <Link to={itemLink(x)} className="min-w-0 truncate text-text no-underline hover:underline">
                {x.name}
              </Link>
              <span
                className={`shrink-0 text-[12.5px] tabular-nums ${stockState(x.stock, x.min_stock) === "negative" ? "text-warn-text" : "text-muted"}`}
              >
                {Number(x.reserved) ? `${formatQty(x.available, x.unit)} verfügbar` : formatQty(x.stock, x.unit)} von{" "}
                {formatQty(x.min_stock ?? "0")}
              </span>
            </li>
          ))}
        </ul>
      )}
      {receipts.length > 0 && (
        <div>
          <h3 className="m-0 mb-1 text-[12px] font-semibold text-muted">Letzte Wareneingänge</h3>
          <ul className="m-0 list-none p-0" aria-label="Letzte Wareneingänge">
            {receipts.map((r) => (
              <li key={r.id} className="flex items-baseline justify-between gap-3 py-1 text-[13px]">
                <Link to={`/lager/wareneingang/${r.id}`} className="min-w-0 truncate text-text no-underline hover:underline">
                  {r.party_name ?? "ohne Lieferant"} <span className="text-muted">· {r.number}</span>
                </Link>
                <span className="shrink-0 text-[12.5px] text-muted">
                  {formatDate(r.receipt_date)} · {count(r.line_count, "Position", "Positionen")}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
