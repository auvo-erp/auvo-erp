import { ChevronLeft, ChevronRight, ImageOff, Plus } from "lucide-react";

import { Button, Card, Link, ListCellView, SearchBar, Select, useCan, useListColumns, useNavigate, useSearchParams } from "@auvo/core";

import { formatMoney, formatNumber, GROUP_LABEL, type ItemKind, KIND_LABEL, UNITS, useCategories, useImageUrl, useItems } from "./api";

const PAGE = 50;

function Thumb({ imageId }: { imageId: string | null }) {
  const url = useImageUrl(imageId).data;
  if (!imageId) {
    return (
      <span className="inline-flex size-10 items-center justify-center border border-line-soft text-faint">
        <ImageOff size={15} aria-hidden="true" />
      </span>
    );
  }
  return url ? (
    <img src={url} alt="" className="size-10 border border-line-soft object-cover" />
  ) : (
    <span className="inline-block size-10 border border-line-soft bg-head" />
  );
}

/** Dienstleistungen (`/artikel/leistungen`): Artikel der Art „Leistung“. */
export function ServiceList() {
  return <ItemList scope="services" />;
}

/**
 * Liste der Artikel (`/artikel`, nur Produkte) bzw. der Dienstleistungen; beide Seiten haben
 * einen eigenen Menüeintrag unter Warenwirtschaft.
 */
export function ItemList({ scope = "products" }: { scope?: "products" | "services" }) {
  const services = scope === "services";
  const canWrite = useCan("artikel.write");
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const kind: ItemKind = services ? "service" : "product";
  const category = params.get("gruppe") ?? undefined;
  const archived = params.get("archiv") === "1";
  const offset = Number(params.get("ab") ?? 0);
  const categories = useCategories(services ? "service" : "product").data ?? [];

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  }

  const { data, isLoading, isError, error, isFetching } = useItems({
    q: q || undefined,
    kind,
    category_id: category,
    archived: archived || undefined,
    limit: PAGE,
    offset,
  });
  const categoryName = new Map(categories.map((c) => [c.id, c.name]));
  // Spalten anderer Module, z. B. Bestand aus dem Lager (Platz „artikel.items“, nur Produkte)
  const extra = useListColumns(services ? "artikel.services" : "artikel.items", data?.items.map((i) => i.id) ?? []);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">{services ? "Dienstleistungen" : "Artikel"}</h1>
          <p className="mt-1 mb-0 text-muted">{data ? `${data.total} ${archived ? "archivierte " : ""}${services ? "Leistungen" : "Artikel"}` : "…"}</p>
        </div>
        {canWrite && (
          <Button variant="primary" onClick={() => navigate(services ? "/artikel/neu?art=service" : "/artikel/neu")}>
            <Plus size={16} aria-hidden="true" /> {services ? "Neue Leistung" : "Neuer Artikel"}
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v || null, ab: null })}
          label={services ? "Leistungen durchsuchen" : "Artikel durchsuchen"}
          placeholder="Nummer, Bezeichnung, EAN …"
        />
        {categories.length > 0 && (
          <div className="w-48">
            <Select
              aria-label={GROUP_LABEL[kind].one}
              value={category ?? ""}
              onChange={(e) => update({ gruppe: e.target.value || null, ab: null })}
            >
              <option value="">Alle {GROUP_LABEL[kind].many}</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>
        )}
        <label className="ml-auto inline-flex items-center gap-2 text-muted">
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => update({ archiv: e.target.checked ? "1" : null, ab: null })}
            className="size-4 accent-[var(--color-accent)]"
          />
          Archivierte anzeigen
        </label>
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[760px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="w-14 px-4 py-2.5 font-semibold">
                <span className="sr-only">Bild</span>
              </th>
              <th className="px-3 py-2.5 font-semibold">NR.</th>
              <th className="px-3 py-2.5 font-semibold">BEZEICHNUNG</th>
              <th className="px-3 py-2.5 font-semibold">WARENGRUPPE</th>
              <th className="px-3 py-2.5 font-semibold">EINHEIT</th>
              <th className="px-3 py-2.5 text-right font-semibold">MWST.</th>
              <th className="px-4 py-2.5 text-right font-semibold">PREIS BRUTTO</th>
              {extra.columns.map((c) => (
                <th key={c.key} className={`px-4 py-2.5 font-semibold ${c.align === "right" ? "text-right" : ""}`}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7 + extra.columns.length} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={7 + extra.columns.length} className="px-4 py-8 text-center text-muted">
                  {q || category
                    ? "Keine Treffer."
                    : services
                      ? "Noch keine Leistungen. Lege die erste an."
                      : "Noch keine Artikel. Lege den ersten an."}
                </td>
              </tr>
            )}
            {data?.items.map((i) => (
              <tr key={i.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-2">
                  <Thumb imageId={i.image_id} />
                </td>
                <td className="px-3 py-3 font-mono text-[12.5px] text-muted">{i.number}</td>
                <td className="px-3 py-3">
                  <Link to={services ? `/artikel/leistungen/${i.id}` : `/artikel/${i.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {i.name}
                  </Link>
                  <div className="text-[12px] text-faint">
                    {KIND_LABEL[i.kind]}
                    {i.variant_count > 0 && ` · ${i.variant_count} Varianten`}
                  </div>
                </td>
                <td className="px-3 py-3 text-muted">{(i.category_id && categoryName.get(i.category_id)) ?? "–"}</td>
                <td className="px-3 py-3 text-muted">{UNITS[i.unit] ?? i.unit}</td>
                <td className="px-3 py-3 text-right text-muted">{formatNumber(i.tax_rate)} %</td>
                <td className="px-4 py-3 text-right font-semibold tabular-nums">
                  {i.variant_count > 0 && <span className="font-normal text-faint">ab </span>}
                  {formatMoney(i.price_gross)}
                </td>
                {extra.columns.map((c) => (
                  <td key={c.key} className={`px-4 py-3 tabular-nums ${c.align === "right" ? "text-right" : ""}`}>
                    <ListCellView cell={extra.cell(c.key, i.id)} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.total > PAGE && (
          <div className="flex items-center justify-between border-t border-line-soft px-4 py-3 text-[12.5px] text-muted">
            <span>
              {offset + 1}–{Math.min(offset + PAGE, data.total)} von {data.total}
            </span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => update({ ab: String(Math.max(0, offset - PAGE)) })}>
                <ChevronLeft size={15} aria-hidden="true" /> Zurück
              </Button>
              <Button variant="ghost" disabled={offset + PAGE >= data.total} onClick={() => update({ ab: String(offset + PAGE) })}>
                Weiter <ChevronRight size={15} aria-hidden="true" />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
