import { ArrowDown, ArrowUp, Eye, EyeOff, FolderPlus, Pencil, Plus, Trash2 } from "lucide-react";

import { ApiError, Badge, Button, Card, ErrorBox, http, IconButton, Link, Select, useCan, useDialog } from "@auvo/core";

import { type CategoryNode, categoryTree, useCategories, useShopMutation } from "./api";
import { ConnectionSelect, useConnectionParam } from "./ConnectionSelect";

function message(err: unknown) {
  if (err instanceof ApiError) return Object.values(err.fields)[0] ?? err.message;
  return err instanceof Error ? err.message : String(err);
}

/** Kategorien des Shops: im ERP geführt, beim Abgleich in den Shop geschrieben. */
export function CategoriesPage() {
  const canWrite = useCan("shop.write");
  const dialog = useDialog();
  const { connections, id: connectionId, connection } = useConnectionParam();
  const { data, isLoading, isError, error } = useCategories(connectionId);
  const tree = categoryTree(data ?? []);
  const create = useShopMutation((body: { name: string; parent_id: string | null }) =>
    http.post(`/api/shop/connections/${connectionId}/categories`, body),
  );

  async function add(parent: CategoryNode | null) {
    const name = await dialog.prompt({
      title: parent ? `Unterkategorie von „${parent.name}“` : "Neue Kategorie",
      label: "Name",
      maxLength: 255,
      confirmLabel: "Anlegen",
    });
    if (!name) return;
    try {
      await create.mutateAsync({ name, parent_id: parent?.id ?? null });
    } catch (err) {
      await dialog.alert({ title: "Nicht angelegt", message: message(err) });
    }
  }

  const ready = connection?.catalog && connection.sales_channel_id;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Kategorien</h1>
          <p className="mt-1 mb-0 max-w-[760px] text-muted">
            Der Kategoriebaum unter der Startkategorie des Verkaufskanals. Der erste Abgleich übernimmt ihn aus dem Shop,
            danach führt das ERP: Was hier geändert wird, schreibt der nächste Abgleich in den Shop. Später im Shop
            angelegte Kategorien bleiben stehen, bis sie übernommen oder gelöscht werden.
          </p>
        </div>
        {canWrite && ready && (
          <Button variant="primary" onClick={() => void add(null)}>
            <Plus size={16} aria-hidden="true" /> Kategorie anlegen
          </Button>
        )}
      </div>
      <ConnectionSelect />
      {connections.data?.length === 0 && (
        <Card>
          <p className="m-0 text-muted">
            Zuerst eine <Link to="/shop">Verbindung zum Shop</Link> anlegen.
          </p>
        </Card>
      )}
      {connection && !connection.catalog && (
        <Card>
          <p className="m-0 text-muted">Für dieses System gleicht AuVo noch keine Kategorien ab.</p>
        </Card>
      )}
      {connection?.catalog && !connection.sales_channel_id && (
        <Card>
          <p className="m-0 text-muted">
            Kategorien gehören zu einem Verkaufskanal: In der <Link to="/shop">Verbindung</Link> den Verkaufskanal wählen,
            dann abgleichen.
          </p>
        </Card>
      )}
      {isError && <ErrorBox message={error.message} />}
      {ready && (
        <Card className="overflow-x-auto p-0">
          <table className="w-full border-collapse text-[13.5px]">
            <thead>
              <tr className="bg-head text-left text-[12px] text-muted">
                <th className="px-4 py-2 font-semibold">Kategorie</th>
                <th className="px-4 py-2 text-right font-semibold">Artikel</th>
                <th className="px-4 py-2 font-semibold">Status</th>
                {canWrite && <th className="px-4 py-2" aria-label="Aktionen" />}
              </tr>
            </thead>
            <tbody>
              {isLoading && (
                <tr>
                  <td colSpan={4} className="px-4 py-3 text-muted">
                    Lädt …
                  </td>
                </tr>
              )}
              {data?.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-3 text-muted">
                    Noch keine Kategorien. Der nächste Abgleich übernimmt sie aus dem Shop.
                  </td>
                </tr>
              )}
              {tree.map((node) => (
                <Row key={node.id} node={node} tree={tree} connectionId={connectionId!} canWrite={canWrite} onAdd={add} />
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

function Row({
  node,
  tree,
  connectionId,
  canWrite,
  onAdd,
}: {
  node: CategoryNode;
  tree: CategoryNode[];
  connectionId: string;
  canWrite: boolean;
  onAdd: (parent: CategoryNode) => Promise<void>;
}) {
  const dialog = useDialog();
  const patch = useShopMutation((body: { name?: string; active?: boolean }) => http.patch(`/api/shop/categories/${node.id}`, body));
  const move = useShopMutation((body: { parent_id: string | null; position: number }) =>
    http.put(`/api/shop/categories/${node.id}/position`, body),
  );
  const remove = useShopMutation(() => http.del(`/api/shop/categories/${node.id}`));
  const adopt = useShopMutation(() => http.post(`/api/shop/categories/${node.id}/adopt`, {}));
  const siblings = tree.filter((c) => c.parent_id === node.parent_id);
  const index = siblings.findIndex((c) => c.id === node.id);
  // nicht unter sich selbst oder eigene Unterkategorien
  const inside = new Set<string>([node.id]);
  for (const c of tree) if (c.parent_id && inside.has(c.parent_id)) inside.add(c.id);
  const parents = tree.filter((c) => !inside.has(c.id));

  async function run(action: () => Promise<unknown>, title: string) {
    try {
      await action();
    } catch (err) {
      await dialog.alert({ title, message: message(err) });
    }
  }

  async function rename() {
    const name = await dialog.prompt({ title: "Kategorie umbenennen", label: "Name", initial: node.name, maxLength: 255 });
    if (name && name !== node.name) await run(() => patch.mutateAsync({ name }), "Nicht umbenannt");
  }

  async function del() {
    const ok = await dialog.confirm({
      title: `Kategorie „${node.name}“ löschen?`,
      message:
        "Der nächste Abgleich löscht sie mit allen Unterkategorien auch im Shop. Die Artikel bleiben, sie verlieren nur diese Kategorie.",
      confirmLabel: "Löschen",
      danger: true,
    });
    if (ok) await run(() => remove.mutateAsync(undefined), "Nicht gelöscht");
  }

  return (
    <tr className="border-t border-line-soft align-top">
      <td className="px-4 py-2">
        <div style={{ paddingLeft: `${node.depth * 22}px` }} className={node.active ? "" : "text-muted"}>
          {node.depth > 0 && <span className="text-muted">↳ </span>}
          {node.name}
        </div>
        {node.last_error && <div className="mt-1 text-[12.5px] text-warn-text">{node.last_error}</div>}
      </td>
      <td className="px-4 py-2 text-right tabular-nums">
        {node.product_count > 0 ? (
          <Link to={`/shop/artikel?verbindung=${connectionId}&kategorie=${node.id}`}>{node.product_count}</Link>
        ) : (
          <span className="text-muted">0</span>
        )}
      </td>
      <td className="px-4 py-2">
        <div className="flex flex-wrap gap-1">
          {!node.managed && <Badge tone="warn">nur im Shop</Badge>}
          {node.managed && !node.in_shop && <Badge tone="info">wird angelegt</Badge>}
          {!node.active && <Badge tone="cancelled">inaktiv</Badge>}
        </div>
      </td>
      {canWrite && (
        <td className="px-4 py-2 text-right whitespace-nowrap">
          {!node.managed ? (
            <span className="inline-flex gap-2">
              <Button variant="ghost" onClick={() => void run(() => adopt.mutateAsync(undefined), "Nicht übernommen")}>
                Übernehmen
              </Button>
              <IconButton label={`Kategorie ${node.name} löschen`} onClick={del}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              {index <= 0 ? (
                <span className="inline-block w-[30px]" aria-hidden="true" />
              ) : (
                <IconButton
                  label={`${node.name} nach oben`}
                  onClick={() => void run(() => move.mutateAsync({ parent_id: node.parent_id, position: index - 1 }), "Nicht verschoben")}
                >
                  <ArrowUp size={15} aria-hidden="true" />
                </IconButton>
              )}
              {index >= siblings.length - 1 ? (
                <span className="inline-block w-[30px]" aria-hidden="true" />
              ) : (
                <IconButton
                  label={`${node.name} nach unten`}
                  onClick={() => void run(() => move.mutateAsync({ parent_id: node.parent_id, position: index + 1 }), "Nicht verschoben")}
                >
                  <ArrowDown size={15} aria-hidden="true" />
                </IconButton>
              )}
              <Select
                aria-label={`${node.name} einsortieren unter`}
                className="w-[150px]"
                value={node.parent_id ?? ""}
                onChange={(e) =>
                  void run(() => move.mutateAsync({ parent_id: e.target.value || null, position: 9999 }), "Nicht verschoben")
                }
              >
                <option value="">(oberste Ebene)</option>
                {parents.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.path}
                  </option>
                ))}
              </Select>
              <IconButton label={`Unterkategorie in ${node.name} anlegen`} onClick={() => void onAdd(node)}>
                <FolderPlus size={15} aria-hidden="true" />
              </IconButton>
              <IconButton label={`${node.name} umbenennen`} onClick={() => void rename()}>
                <Pencil size={15} aria-hidden="true" />
              </IconButton>
              <IconButton
                label={node.active ? `${node.name} abschalten` : `${node.name} einschalten`}
                onClick={() => void run(() => patch.mutateAsync({ active: !node.active }), "Nicht geändert")}
              >
                {node.active ? <EyeOff size={15} aria-hidden="true" /> : <Eye size={15} aria-hidden="true" />}
              </IconButton>
              <IconButton label={`Kategorie ${node.name} löschen`} onClick={del}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            </span>
          )}
        </td>
      )}
    </tr>
  );
}
