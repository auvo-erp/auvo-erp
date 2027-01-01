import {
  Card,
  FilterChips,
  type FilterOption,
  formatMoney,
  Link,
  Pagination,
  SearchBar,
  Select,
  StatTile,
  useListParams,
} from "@auvo/core";

import { formatQty, itemLink, type StockFilter, stockState, useCategories, useOrdersActive, useStock, useSummary } from "./api";

const PAGE = 50;
const FILTERS: FilterOption<Exclude<StockFilter, "all">>[] = [
  { value: undefined, label: "Alle" },
  { value: "below", label: "Unter Mindestbestand" },
  { value: "negative", label: "Negativ" },
  { value: "untracked", label: "Nicht geführt" },
];

/** Bestand aller lagerfähigen Artikel mit Suche, Warengruppe und Filtern. */
export function StockList() {
  const list = useListParams();
  const q = list.get("q") ?? "";
  const filter = (list.get("filter") as StockFilter | undefined) ?? "all";
  const categoryId = list.get("gruppe") ?? "";
  const offset = list.offset;
  const categories = useCategories();
  const summary = useSummary();

  const orders = useOrdersActive();
  const columns = orders ? 8 : 6;
  const { data, isLoading, isError, error, isFetching } = useStock({
    q: q || undefined,
    category_id: categoryId || undefined,
    filter,
    limit: PAGE,
    offset,
  });
  const s = summary.data;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Bestand</h1>
        <p className="mt-1 mb-0 text-muted">{data ? `${data.total} Artikel` : "…"}</p>
      </div>

      {s && (
        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          <StatTile label="Geführte Artikel" value={String(s.tracked_count)} />
          <StatTile
            label="Unter Mindestbestand"
            value={String(s.below_count)}
            tone={s.below_count ? "warn" : "normal"}
            to={s.below_count ? "/lager/nachbestellen" : undefined}
          />
          <StatTile
            label="Negativer Bestand"
            value={String(s.negative_count)}
            tone={s.negative_count ? "warn" : "normal"}
            to={s.negative_count ? "/lager?filter=negative" : undefined}
          />
          <StatTile
            label="Lagerwert"
            value={formatMoney(s.value)}
            hint={s.without_price ? `zu Einkaufspreisen netto, ${s.without_price} Artikel ohne Preis` : "zu Einkaufspreisen netto"}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Bestand durchsuchen"
          placeholder="Nummer, Bezeichnung, EAN …"
        />
        <FilterChips
          label="Filter"
          options={FILTERS}
          value={filter === "all" ? undefined : filter}
          onChange={(v) => list.set({ filter: v })}
        />
        <div className="w-[200px]">
          <Select aria-label="Warengruppe" value={categoryId} onChange={(e) => list.set({ gruppe: e.target.value })}>
            <option value="">Alle Warengruppen</option>
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[760px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NUMMER</th>
              <th className="px-3 py-2.5 font-semibold">BEZEICHNUNG</th>
              <th className="px-3 py-2.5 font-semibold">LAGERPLATZ</th>
              <th className="px-3 py-2.5 text-right font-semibold">BESTAND</th>
              {orders && <th className="px-3 py-2.5 text-right font-semibold">RESERVIERT</th>}
              {orders && <th className="px-3 py-2.5 text-right font-semibold">VERFÜGBAR</th>}
              <th className="px-3 py-2.5 text-right font-semibold">MINDESTENS</th>
              <th className="px-4 py-2.5 text-right font-semibold">WERT</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={columns} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={columns} className="px-4 py-8 text-center text-muted">
                  {q || categoryId || filter !== "all" ? "Keine Treffer." : "Noch keine Produkte. Lege sie unter Artikel an."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => {
              const state = stockState(x.stock, x.min_stock, x.tracked, x.available);
              return (
                <tr key={x.item_id} className="border-t border-line-soft hover:bg-card-hover">
                  <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number}</td>
                  <td className="px-3 py-3">
                    <Link to={itemLink(x)} className="font-semibold text-text no-underline hover:text-accent">
                      {x.name}
                    </Link>
                    {!x.tracked && <div className="text-[12px] text-faint">Bestand nicht geführt</div>}
                  </td>
                  <td className="px-3 py-3 text-muted">{x.bin ?? "–"}</td>
                  <td
                    className={`px-3 py-3 text-right tabular-nums ${
                      state === "ok" ? "" : "font-semibold text-warn-text"
                    }`}
                  >
                    {formatQty(x.stock, x.unit)}
                  </td>
                  {orders && (
                    <td className="px-3 py-3 text-right text-muted tabular-nums">
                      {Number(x.reserved) ? formatQty(x.reserved) : "–"}
                    </td>
                  )}
                  {orders && (
                    <td className={`px-3 py-3 text-right tabular-nums ${Number(x.available) < 0 && x.tracked ? "text-warn-text" : ""}`}>
                      {x.tracked ? formatQty(x.available) : "–"}
                    </td>
                  )}
                  <td className="px-3 py-3 text-right text-muted tabular-nums">
                    {x.min_stock === null ? "–" : formatQty(x.min_stock)}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">
                    {x.value !== null ? (
                      formatMoney(x.value)
                    ) : Number(x.stock) > 0 && x.tracked ? (
                      <span className="text-faint">ohne Preis</span>
                    ) : (
                      <span className="text-faint">–</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>

      {data && <Pagination offset={offset} limit={PAGE} total={data.total} onChange={list.setOffset} />}
    </div>
  );
}
