import { Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  http,
  IconButton,
  Input,
  Link,
  Select,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  type Connection,
  type ConnectionInput,
  RESULT_LABEL,
  type SalesChannel,
  SYSTEM_LABEL,
  SYSTEMS,
  type System,
  useConnections,
  useShopMutation,
} from "./api";

const HINTS: Record<System, { url: string; key?: string; secret: string; help: string }> = {
  shopware: {
    url: "https://shop.example.com",
    key: "Zugangsschlüssel",
    secret: "Geheimschlüssel",
    help: "In Shopware unter Einstellungen → System → Integrationen eine Integration anlegen (Administrator oder passende Rolle) und deren Zugangsschlüssel und Geheimschlüssel eintragen.",
  },
  prestashop: {
    url: "https://shop.example.com",
    secret: "Webservice-Schlüssel",
    help: "Vorläufig, ungeprüft: liest Bestellungen und schreibt den Bestand; Artikel legt das ERP in PrestaShop noch nicht an.",
  },
  shopify: {
    url: "https://mein-shop.myshopify.com",
    secret: "Admin-API-Token",
    help: "Vorläufig, ungeprüft: liest Bestellungen und schreibt den Bestand; Artikel legt das ERP in Shopify noch nicht an.",
  },
};

function dateTime(value: string | null) {
  return value ? new Date(value).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "noch nie";
}

function message(err: unknown) {
  if (err instanceof ApiError) return Object.values(err.fields)[0] ?? err.message;
  return err instanceof Error ? err.message : String(err);
}

/** Verbindungen zu Shops: anlegen, testen, abgleichen; Stand des letzten Abgleichs. */
export function ShopPage() {
  const canWrite = useCan("shop.write");
  const { data, isLoading, isError, error } = useConnections();
  const [editing, setEditing] = useState<Connection | "new" | null>(null);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Shop</h1>
          <p className="mt-1 mb-0 max-w-[760px] text-muted">
            Das ERP führt die Artikel: freigegebene Artikel mit Varianten, Preisen und verfügbarem Bestand gehen in den
            Shop. Bestellungen werden zu Aufträgen; erledigte Aufträge meldet das ERP zurück. Der Abgleich läuft alle 15
            Minuten.
          </p>
        </div>
        {canWrite && editing === null && (
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={16} aria-hidden="true" /> Verbindung anlegen
          </Button>
        )}
      </div>

      {editing !== null && (
        <ConnectionForm connection={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      )}
      {isError && <ErrorBox message={error.message} />}
      {isLoading && <p className="text-muted">Lädt …</p>}
      {data?.length === 0 && editing === null && (
        <Card>
          <p className="m-0 text-muted">Noch kein Shop verbunden.</p>
        </Card>
      )}
      {data?.map((c) => (
        <ConnectionCard key={c.id} connection={c} canWrite={canWrite} onEdit={() => setEditing(c)} />
      ))}
    </div>
  );
}

function ConnectionCard({ connection: c, canWrite, onEdit }: { connection: Connection; canWrite: boolean; onEdit: () => void }) {
  const dialog = useDialog();
  const sync = useShopMutation(() => http.post<Record<string, number>>(`/api/shop/connections/${c.id}/sync`, {}));
  const test = useShopMutation(() => http.post<{ sales_channels: SalesChannel[] }>(`/api/shop/connections/${c.id}/test`, {}));
  const remove = useShopMutation(() => http.del(`/api/shop/connections/${c.id}`));
  const result = Object.entries(c.last_result ?? {}).filter(([k, v]) => v > 0 && RESULT_LABEL[k]);

  async function runTest() {
    try {
      const r = await test.mutateAsync(undefined);
      const channels = r.sales_channels.map((s) => s.name).join(", ");
      await dialog.alert({
        title: "Verbindung funktioniert",
        message: channels ? `Verkaufskanäle: ${channels}` : "Der Shop hat geantwortet.",
      });
    } catch (err) {
      await dialog.alert({ title: "Verbindung gescheitert", message: message(err) });
    }
  }

  async function runSync() {
    try {
      await sync.mutateAsync(undefined);
    } catch (err) {
      await dialog.alert({ title: "Abgleich gescheitert", message: message(err) });
    }
  }

  async function del() {
    const ok = await dialog.confirm({
      title: `Verbindung „${c.name}“ löschen?`,
      message: "Zuordnungen und die Liste der Bestellungen dieser Verbindung gehen verloren. Aufträge, Kunden und Artikel im ERP bleiben, im Shop ändert sich nichts.",
      confirmLabel: "Löschen",
    });
    if (ok) await remove.mutateAsync(undefined);
  }

  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle title={c.name} />
          <div className="text-[13px] text-muted">
            {SYSTEM_LABEL[c.system] ?? c.system} · {c.base_url}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!c.enabled && <Badge tone="cancelled">abgeschaltet</Badge>}
          {c.last_error ? <Badge tone="warn">Fehler</Badge> : c.last_sync_at && <Badge tone="good">in Ordnung</Badge>}
          {canWrite && (
            <>
              <IconButton label={`Verbindung ${c.name} bearbeiten`} onClick={onEdit}>
                <Pencil size={15} aria-hidden="true" />
              </IconButton>
              <IconButton label={`Verbindung ${c.name} löschen`} onClick={del}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            </>
          )}
        </div>
      </div>

      <dl className="m-0 grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] sm:grid-cols-4">
        <div>
          <dt className="text-muted">Letzter Abgleich</dt>
          <dd className="m-0">{dateTime(c.last_sync_at)}</dd>
        </div>
        <div>
          <dt className="text-muted">Bestellungen ab</dt>
          <dd className="m-0">{c.orders_since ? formatDate(c.orders_since) : "– (holt keine)"}</dd>
        </div>
        <div>
          <dt className="text-muted">Artikel im Shop</dt>
          <dd className="m-0">
            <Link to={`/shop/artikel?verbindung=${c.id}`}>
              {c.products_linked} verknüpft
              {c.products_pending > 0 && `, ${c.products_pending} werden angelegt`}
            </Link>
            {c.products_unmatched > 0 && (
              <div>
                <Link to={`/shop/artikel?verbindung=${c.id}&status=unmatched`}>{c.products_unmatched} ohne Artikel im ERP</Link>
              </div>
            )}
            {c.products_failed > 0 && (
              <div>
                <Link to={`/shop/artikel?verbindung=${c.id}&status=failed`} className="text-warn-text">
                  {c.products_failed} mit Fehler
                </Link>
              </div>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Bestellungen</dt>
          <dd className="m-0">
            {c.orders_review > 0 ? (
              <Link to="/shop/bestellungen?status=review" className="text-warn-text">
                {c.orders_review} zu klären
              </Link>
            ) : (
              <Link to="/shop/bestellungen">alle ansehen</Link>
            )}
          </dd>
        </div>
      </dl>

      {c.last_error && <ErrorBox message={c.last_error} />}
      {result.length > 0 && (
        <p className="m-0 text-[13px] text-muted">
          Zuletzt: {result.map(([k, v]) => `${v} ${RESULT_LABEL[k]}`).join(" · ")}
        </p>
      )}
      {c.last_result?.hint_no_since && (
        <p className="m-0 text-[13px] text-warn-text">Ohne Stichtag holt der Abgleich keine Bestellungen.</p>
      )}

      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" onClick={() => void runSync()} disabled={sync.isPending || !c.enabled}>
            <RefreshCw size={15} aria-hidden="true" /> {sync.isPending ? "Gleicht ab …" : "Jetzt abgleichen"}
          </Button>
          <Button onClick={() => void runTest()} disabled={test.isPending}>
            Verbindung testen
          </Button>
        </div>
      )}
    </Card>
  );
}

function ConnectionForm({ connection, onDone }: { connection: Connection | null; onDone: () => void }) {
  const [form, setForm] = useState<ConnectionInput>({
    name: connection?.name ?? "",
    system: connection?.system ?? "shopware",
    base_url: connection?.base_url ?? "",
    client_id: connection?.client_id ?? "",
    secret: "",
    enabled: connection?.enabled ?? true,
    sales_channel_id: connection?.sales_channel_id ?? null,
    orders_since: connection?.orders_since ?? new Date().toISOString().slice(0, 10),
  });
  const [channels, setChannels] = useState<SalesChannel[]>([]);
  const [error, setError] = useState<string | null>(null);
  const save = useShopMutation((body: ConnectionInput) =>
    connection ? http.put(`/api/shop/connections/${connection.id}`, body) : http.post("/api/shop/connections", body),
  );
  const loadChannels = useShopMutation(() =>
    http.post<{ sales_channels: SalesChannel[] }>(`/api/shop/connections/${connection?.id}/test`, {}),
  );
  const hint = HINTS[form.system];
  // Neue Adresse: Der gespeicherte Schlüssel ginge sonst dorthin
  const moved = !!connection && (form.base_url.trim().replace(/\/+$/, "") !== connection.base_url || form.system !== connection.system);
  const set = (patch: Partial<ConnectionInput>) => setForm((f) => ({ ...f, ...patch }));

  async function submit() {
    setError(null);
    try {
      await save.mutateAsync({ ...form, client_id: form.client_id || null, secret: form.secret || null });
      onDone();
    } catch (err) {
      setError(message(err));
    }
  }

  async function fetchChannels() {
    setError(null);
    try {
      setChannels((await loadChannels.mutateAsync(undefined)).sales_channels);
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title={connection ? `Verbindung „${connection.name}“ bearbeiten` : "Neue Shop-Verbindung"} />
      <p className="m-0 text-[13px] text-muted">{hint.help}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name">{(id) => <Input id={id} value={form.name} onChange={(e) => set({ name: e.target.value })} />}</Field>
        <Field label="System">
          {(id) => (
            <Select id={id} value={form.system} onChange={(e) => set({ system: e.target.value as System })}>
              {SYSTEMS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Adresse des Shops" hint="Nur https://">
          {(id) => <Input id={id} value={form.base_url} placeholder={hint.url} onChange={(e) => set({ base_url: e.target.value })} />}
        </Field>
        {hint.key && (
          <Field label={hint.key}>
            {(id) => <Input id={id} value={form.client_id ?? ""} autoComplete="off" onChange={(e) => set({ client_id: e.target.value })} />}
          </Field>
        )}
        <Field label={hint.secret} hint={moved ? "Bitte neu eingeben, weil die Adresse geändert ist" : connection?.has_secret ? "Gespeichert; leer lassen, um ihn zu behalten" : undefined}>
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" value={form.secret ?? ""} onChange={(e) => set({ secret: e.target.value })} />
          )}
        </Field>
        <Field label="Bestellungen ab" hint="Ältere Bestellungen werden nicht übernommen">
          {(id) => <Input id={id} type="date" value={form.orders_since ?? ""} onChange={(e) => set({ orders_since: e.target.value || null })} />}
        </Field>
        {form.system === "shopware" && (
          <Field label="Verkaufskanal (neue Artikel, Kategorien)" hint={connection ? undefined : "Nach dem Speichern über „Kanäle laden“ wählbar"}>
            {(id) =>
              channels.length > 0 ? (
                <Select id={id} value={form.sales_channel_id ?? ""} onChange={(e) => set({ sales_channel_id: e.target.value || null })}>
                  <option value="">– keiner –</option>
                  {channels.map((ch) => (
                    <option key={ch.id} value={ch.id}>
                      {ch.name}
                    </option>
                  ))}
                </Select>
              ) : (
                <div className="flex items-center gap-2">
                  <Input id={id} value={form.sales_channel_id ?? ""} readOnly placeholder="– keiner –" />
                  {connection && (
                    <Button onClick={() => void fetchChannels()} disabled={loadChannels.isPending}>
                      Kanäle laden
                    </Button>
                  )}
                </div>
              )
            }
          </Field>
        )}
      </div>
      <Checkbox label="Aktiv (im Abgleich alle 15 Minuten)" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
      {error && <ErrorBox message={error} />}
      <div className="flex gap-2">
        <Button variant="primary" disabled={save.isPending || !form.name || !form.base_url} onClick={() => void submit()}>
          Speichern
        </Button>
        <Button onClick={onDone}>Abbrechen</Button>
      </div>
    </Card>
  );
}
