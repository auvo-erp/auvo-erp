import { Link2Off, Plus, X } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  type BadgeTone,
  Button,
  Card,
  ErrorBox,
  FilterChips,
  formatNumber,
  http,
  IconButton,
  Input,
  Link,
  Pagination,
  SearchBar,
  Select,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  type CategoryNode,
  categoryTree,
  type ItemHit,
  type ProductState,
  setProductCategories,
  type ShopProduct,
  useCategories,
  useItemSearch,
  useProducts,
  useShopMutation,
} from "./api";
import { ConnectionSelect, useConnectionParam } from "./ConnectionSelect";

const PAGE = 50;

const STATE: Record<ProductState, { label: string; tone: BadgeTone }> = {
  linked: { label: "verknüpft", tone: "good" },
  pending: { label: "wird angelegt", tone: "info" },
  unmatched: { label: "ohne Artikel", tone: "warn" },
};

function message(err: unknown) {
  if (err instanceof ApiError) return Object.values(err.fields)[0] ?? err.message;
  return err instanceof Error ? err.message : String(err);
}

/** Artikel im Shop: Zuordnung Shop ↔ ERP, Artikel für den Shop freigeben, Shop-Produkte übernehmen. */
export function ProductsPage() {
  const canWrite = useCan("shop.write");
  const { list, connections, id: connectionId, connection } = useConnectionParam();
  const state = list.get("status");
  const q = list.get("q") ?? "";
  const categoryId = list.get("kategorie");
  const { data, isLoading, isError, error } = useProducts(connectionId, {
    state,
    q: q || undefined,
    category_id: categoryId,
    limit: PAGE,
    offset: list.offset,
  });
  const tree = categoryTree(useCategories(connectionId).data ?? []);
  const withCategories = tree.length > 0;
  const [adding, setAdding] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const selectable = canWrite && withCategories;
  const columns = 4 + (canWrite ? 1 : 0) + (withCategories ? 1 : 0) + (selectable ? 1 : 0);
  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Artikel im Shop</h1>
          <p className="mt-1 mb-0 max-w-[760px] text-muted">
            Freigegebene Artikel legt der nächste Abgleich mit allen Varianten im Shop an; danach schreibt das ERP Name,
            Beschreibung, Preis, EAN und den verfügbaren Bestand. Produkte, die es nur im Shop gibt, lassen sich einem
            Artikel zuordnen oder einmalig als Artikel übernehmen.
          </p>
        </div>
        {canWrite && connection?.catalog && !adding && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={16} aria-hidden="true" /> Artikel im Shop anbieten
          </Button>
        )}
      </div>

      {connections.data && connections.data.length === 0 && (
        <Card>
          <p className="m-0 text-muted">
            Zuerst eine <Link to="/shop">Verbindung zum Shop</Link> anlegen.
          </p>
        </Card>
      )}
      {adding && connectionId && <Release connectionId={connectionId} onDone={() => setAdding(false)} />}

      <div className="flex flex-wrap items-start gap-3">
        <ConnectionSelect />
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Produkte suchen"
          placeholder="Artikelnummer, Bezeichnung …"
          className="min-w-[240px] flex-1"
        />
        {withCategories && (
          <Select
            aria-label="Nach Kategorie filtern"
            className="w-[240px]"
            value={categoryId ?? ""}
            onChange={(e) => list.set({ kategorie: e.target.value || null })}
          >
            <option value="">Alle Kategorien</option>
            {tree.map((c) => (
              <option key={c.id} value={c.id}>
                {c.path}
              </option>
            ))}
          </Select>
        )}
      </div>
      <FilterChips
        label="Status"
        value={state}
        onChange={(v) => list.set({ status: v })}
        options={[
          { value: undefined, label: "Alle" },
          { value: "linked", label: "Verknüpft" },
          { value: "pending", label: "Wird angelegt" },
          { value: "unmatched", label: "Ohne Artikel im ERP" },
          { value: "failed", label: "Mit Fehler" },
        ]}
      />

      {selectable && selected.size > 0 && connectionId && (
        <BulkCategories connectionId={connectionId} tree={tree} ids={[...selected]} onDone={() => setSelected(new Set())} />
      )}
      <Card className="overflow-x-auto p-0">
        {isError && <ErrorBox message={error.message} />}
        <table className="w-full border-collapse text-[13.5px]">
          <thead>
            <tr className="bg-head text-left text-[12px] text-muted">
              {selectable && <th className="w-8 px-4 py-2" aria-label="Auswahl" />}
              <th className="px-4 py-2 font-semibold">Im Shop</th>
              <th className="px-4 py-2 font-semibold">Artikel im ERP</th>
              {withCategories && <th className="px-4 py-2 font-semibold">Kategorien</th>}
              <th className="px-4 py-2 text-right font-semibold">Bestand gemeldet</th>
              <th className="px-4 py-2 font-semibold">Status</th>
              {canWrite && <th className="px-4 py-2" aria-label="Aktionen" />}
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={columns} className="px-4 py-3 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={columns} className="px-4 py-3 text-muted">
                  Keine Produkte. Der Abgleich liest die Produkte des Shops und ordnet sie über Artikelnummer oder EAN zu.
                </td>
              </tr>
            )}
            {data?.items.map((row) => (
              <Row
                key={row.id}
                row={row}
                canWrite={canWrite}
                connectionId={connectionId!}
                tree={withCategories ? tree : null}
                selected={selectable ? selected.has(row.id) : null}
                onToggle={() => toggle(row.id)}
              />
            ))}
          </tbody>
        </table>
      </Card>
      {data && <Pagination offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />}
    </div>
  );
}

function Row({
  row,
  canWrite,
  connectionId,
  tree,
  selected,
  onToggle,
}: {
  row: ShopProduct;
  canWrite: boolean;
  connectionId: string;
  tree: CategoryNode[] | null;
  selected: boolean | null;
  onToggle: () => void;
}) {
  const dialog = useDialog();
  const sortable = Boolean(row.item_id) && !row.is_variant;
  const [linking, setLinking] = useState(false);
  const unlink = useShopMutation(() => http.del(`/api/shop/products/${row.id}`));
  const importItem = useShopMutation(() => http.post<{ number: string }>(`/api/shop/products/${row.id}/import`, {}));
  const state = STATE[row.state];

  async function doUnlink() {
    const ok = await dialog.confirm({
      title: "Zuordnung lösen?",
      message:
        row.state === "pending"
          ? "Der Artikel wird nicht im Shop angelegt."
          : "Im Shop bleibt das Produkt, wie es ist; das ERP schreibt nichts mehr dorthin.",
      confirmLabel: "Lösen",
    });
    if (ok) await unlink.mutateAsync(undefined);
  }

  async function doImport() {
    const ok = await dialog.confirm({
      title: "Als Artikel übernehmen?",
      message: "Das Produkt wird mit seinen Varianten als Artikel angelegt. Danach führt das ERP die Daten.",
      confirmLabel: "Übernehmen",
    });
    if (!ok) return;
    try {
      const r = await importItem.mutateAsync(undefined);
      await dialog.alert({ title: "Übernommen", message: `Artikel ${r.number} angelegt.` });
    } catch (err) {
      await dialog.alert({ title: "Nicht übernommen", message: message(err) });
    }
  }

  return (
    <tr className="border-t border-line-soft align-top">
      {selected !== null && (
        <td className="px-4 py-2">
          {sortable && (
            <input type="checkbox" aria-label={`${row.sku ?? row.name} auswählen`} checked={selected} onChange={onToggle} />
          )}
        </td>
      )}
      <td className="px-4 py-2">
        {row.is_variant && <span className="text-muted">↳ </span>}
        <span className="font-mono text-[12px] text-muted">{row.sku ?? "–"}</span> {row.name ?? ""}
        {!row.external_id && <div className="text-[12px] text-muted">noch nicht im Shop</div>}
      </td>
      <td className="px-4 py-2">
        {row.item_id ? (
          <Link to={`/artikel/${row.item_parent_id ?? row.item_id}`} className="text-text hover:text-accent">
            <span className="font-mono text-[12px] text-muted">{row.item_number}</span> {row.item_name}
          </Link>
        ) : linking ? (
          <ItemLink rowId={row.id} onDone={() => setLinking(false)} />
        ) : (
          <span className="text-muted">–</span>
        )}
      </td>
      {tree && (
        <td className="px-4 py-2">
          {sortable ? (
            <RowCategories row={row} tree={tree} connectionId={connectionId} canWrite={canWrite} />
          ) : (
            <span className="text-[12px] text-muted">{row.is_variant ? "wie Grundartikel" : "–"}</span>
          )}
        </td>
      )}
      <td className="px-4 py-2 text-right tabular-nums">{row.pushed_stock !== null ? formatNumber(row.pushed_stock) : "–"}</td>
      <td className="px-4 py-2">
        <Badge tone={state.tone}>{state.label}</Badge>
        {row.last_error && <div className="mt-1 text-[12.5px] text-warn-text">{row.last_error}</div>}
      </td>
      {canWrite && (
        <td className="px-4 py-2 text-right whitespace-nowrap">
          {row.state === "unmatched" && !linking && (
            <span className="inline-flex gap-2">
              <Button variant="ghost" onClick={() => setLinking(true)}>
                Zuordnen
              </Button>
              {!row.is_variant && (
                <Button variant="ghost" onClick={() => void doImport()} disabled={importItem.isPending}>
                  Übernehmen
                </Button>
              )}
            </span>
          )}
          {row.state !== "unmatched" && (
            <IconButton label={`Zuordnung von ${row.sku ?? row.name ?? "Produkt"} lösen`} onClick={doUnlink}>
              <Link2Off size={15} aria-hidden="true" />
            </IconButton>
          )}
        </td>
      )}
    </tr>
  );
}

function RowCategories({
  row,
  tree,
  connectionId,
  canWrite,
}: {
  row: ShopProduct;
  tree: CategoryNode[];
  connectionId: string;
  canWrite: boolean;
}) {
  const dialog = useDialog();
  const change = useShopMutation((body: { add?: string[]; remove?: string[] }) =>
    setProductCategories(connectionId, { product_ids: [row.id], ...body }),
  );
  const mine = tree.filter((c) => row.category_ids.includes(c.id));

  async function run(body: { add?: string[]; remove?: string[] }) {
    try {
      await change.mutateAsync(body);
    } catch (err) {
      await dialog.alert({ title: "Kategorien nicht geändert", message: message(err) });
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap gap-1">
        {mine.map((c) => (
          <span key={c.id} className="inline-flex items-center gap-1 bg-head px-2 py-0.5 text-[12px]" title={c.path}>
            {c.name}
            {canWrite && (
              <button
                type="button"
                className="text-muted hover:text-text"
                aria-label={`Kategorie ${c.name} entfernen`}
                onClick={() => void run({ remove: [c.id] })}
              >
                <X size={12} aria-hidden="true" />
              </button>
            )}
          </span>
        ))}
      </div>
      {canWrite && (
        <Select
          aria-label={`Kategorie für ${row.sku ?? row.name} hinzufügen`}
          className="w-[180px]"
          value=""
          onChange={(e) => e.target.value && void run({ add: [e.target.value] })}
        >
          <option value="">+ Kategorie</option>
          {tree
            .filter((c) => !row.category_ids.includes(c.id))
            .map((c) => (
              <option key={c.id} value={c.id}>
                {c.path}
              </option>
            ))}
        </Select>
      )}
    </div>
  );
}

function BulkCategories({
  connectionId,
  tree,
  ids,
  onDone,
}: {
  connectionId: string;
  tree: CategoryNode[];
  ids: string[];
  onDone: () => void;
}) {
  const dialog = useDialog();
  const [category, setCategory] = useState("");
  const change = useShopMutation((body: { add?: string[]; remove?: string[] }) =>
    setProductCategories(connectionId, { product_ids: ids, ...body }),
  );

  async function run(body: { add?: string[]; remove?: string[] }) {
    try {
      await change.mutateAsync(body);
      onDone();
    } catch (err) {
      await dialog.alert({ title: "Kategorien nicht geändert", message: message(err) });
    }
  }

  return (
    <Card className="flex flex-wrap items-center gap-2">
      <span className="text-[13px]">{ids.length} markiert:</span>
      <Select aria-label="Kategorie für die markierten Artikel" className="w-[260px]" value={category} onChange={(e) => setCategory(e.target.value)}>
        <option value="">Kategorie wählen …</option>
        {tree.map((c) => (
          <option key={c.id} value={c.id}>
            {c.path}
          </option>
        ))}
      </Select>
      <Button variant="primary" disabled={!category || change.isPending} onClick={() => void run({ add: [category] })}>
        Kategorie zuordnen
      </Button>
      <Button disabled={!category || change.isPending} onClick={() => void run({ remove: [category] })}>
        Kategorie entfernen
      </Button>
      <Button variant="ghost" onClick={onDone}>
        Auswahl aufheben
      </Button>
    </Card>
  );
}

function ItemPicker({ label, variants, onPick }: { label: string; variants?: boolean; onPick: (hit: ItemHit) => void }) {
  const [q, setQ] = useState("");
  const hits = useItemSearch(q, variants);
  return (
    <div className="relative max-w-[460px]">
      <Input type="search" aria-label={label} value={q} autoFocus onChange={(e) => setQ(e.target.value)} placeholder="Nummer, Bezeichnung, EAN …" />
      {q.trim() && (
        <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
          {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
          {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Artikel gefunden.</li>}
          {hits.data?.map((h) => (
            <li key={h.id}>
              <button
                type="button"
                onClick={() => onPick(h)}
                className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
              >
                <span>
                  <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.name}
                </span>
                {h.variant_count > 0 && <span className="text-muted">{h.variant_count} Varianten</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ItemLink({ rowId, onDone }: { rowId: string; onDone: () => void }) {
  const dialog = useDialog();
  const link = useShopMutation((itemId: string) => http.put(`/api/shop/products/${rowId}/item`, { item_id: itemId }));
  return (
    <div className="flex flex-col gap-2">
      <ItemPicker
        label="Artikel zuordnen"
        variants
        onPick={(hit) =>
          void link.mutateAsync(hit.id).then(onDone, (err: unknown) => dialog.alert({ title: "Nicht zugeordnet", message: message(err) }))
        }
      />
      <div>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </div>
  );
}

function Release({ connectionId, onDone }: { connectionId: string; onDone: () => void }) {
  const dialog = useDialog();
  const release = useShopMutation((itemId: string) =>
    http.post<{ added: number }>(`/api/shop/connections/${connectionId}/products`, { item_id: itemId }),
  );

  async function pick(hit: ItemHit) {
    try {
      const r = await release.mutateAsync(hit.id);
      await dialog.alert({
        title: r.added ? "Freigegeben" : "Schon freigegeben",
        message: r.added
          ? `${hit.number} ${hit.name}${hit.variant_count ? ` mit ${hit.variant_count} Varianten` : ""} wird beim nächsten Abgleich im Shop angelegt.`
          : "Der Artikel ist schon im Shop oder freigegeben.",
      });
      onDone();
    } catch (err) {
      await dialog.alert({ title: "Nicht freigegeben", message: message(err) });
    }
  }

  return (
    <Card className="flex flex-col gap-2">
      <ItemPicker label="Artikel für den Shop" onPick={(hit) => void pick(hit)} />
      <div>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </Card>
  );
}
