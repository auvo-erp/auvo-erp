import { useState } from "react";

import {
  ApiError,
  Badge,
  type BadgeTone,
  Button,
  Card,
  ErrorBox,
  FilterChips,
  formatDate,
  formatMoney,
  http,
  Link,
  Pagination,
  type PartyChoice,
  PartyPicker,
  SearchBar,
  useCan,
  useDialog,
  useListParams,
} from "@auvo/core";

import { type OrderState, type ShopOrder, useShopMutation, useShopOrders } from "./api";

const PAGE = 50;

const STATE: Record<OrderState, { label: string; tone: BadgeTone }> = {
  imported: { label: "übernommen", tone: "good" },
  review: { label: "zu klären", tone: "warn" },
  skipped: { label: "übersprungen", tone: "cancelled" },
};

const ORDER_STATUS: Record<string, string> = {
  draft: "Entwurf",
  confirmed: "bestätigt",
  in_progress: "in Arbeit",
  done: "erledigt",
  cancelled: "storniert",
};

const SHOP_STATE: Record<string, string> = {
  open: "offen",
  in_progress: "in Bearbeitung",
  completed: "abgeschlossen",
  cancelled: "storniert",
};

const PAYMENT: Record<string, string> = {
  paid: "bezahlt",
  open: "offen",
  authorized: "autorisiert",
  paid_partially: "teilweise bezahlt",
  refunded: "erstattet",
  cancelled: "abgebrochen",
  failed: "fehlgeschlagen",
  pending: "ausstehend",
};

/** Bestellungen aus den Shops und was das ERP daraus gemacht hat. */
export function OrdersPage() {
  const canWrite = useCan("shop.write");
  const list = useListParams();
  const q = list.get("q") ?? "";
  const state = list.get("status") as OrderState | undefined;
  const { data, isLoading, isError, error } = useShopOrders({ state, q: q || undefined, limit: PAGE, offset: list.offset });

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Bestellungen</h1>
        <p className="mt-1 mb-0 max-w-[760px] text-muted">
          Jede Bestellung wird ein Auftrag. Sind alle Artikel zugeordnet und stimmt die Summe, ist er gleich bestätigt
          und reserviert den Bestand. Was nicht passt, wartet hier auf Klärung.
        </p>
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Bestellungen suchen"
          placeholder="Bestellnummer, Kunde …"
          className="min-w-[240px] flex-1"
        />
      </div>
      <FilterChips
        label="Status"
        value={state}
        onChange={(v) => list.set({ status: v })}
        options={[
          { value: undefined, label: "Alle" },
          { value: "review", label: "Zu klären" },
          { value: "imported", label: "Übernommen" },
          { value: "skipped", label: "Übersprungen" },
        ]}
      />
      <Card className="overflow-x-auto p-0">
        {isError && <ErrorBox message={error.message} />}
        <table className="w-full border-collapse text-[13.5px]">
          <thead>
            <tr className="bg-head text-left text-[12px] text-muted">
              <th className="px-4 py-2 font-semibold">Datum</th>
              <th className="px-4 py-2 font-semibold">Bestellung</th>
              <th className="px-4 py-2 font-semibold">Kunde</th>
              <th className="px-4 py-2 text-right font-semibold">Summe</th>
              <th className="px-4 py-2 font-semibold">Im Shop</th>
              <th className="px-4 py-2 font-semibold">Im ERP</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-3 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-3 text-muted">
                  Keine Bestellungen gefunden.
                </td>
              </tr>
            )}
            {data?.items.map((row) => <Row key={row.id} row={row} canWrite={canWrite} />)}
          </tbody>
        </table>
      </Card>
      {data && <Pagination offset={list.offset} limit={PAGE} total={data.total} onChange={list.setOffset} />}
    </div>
  );
}

function Row({ row, canWrite }: { row: ShopOrder; canWrite: boolean }) {
  const dialog = useDialog();
  const [choosing, setChoosing] = useState(false);
  const retry = useShopMutation(() => http.post<{ state: OrderState; message: string | null }>(`/api/shop/orders/${row.id}/retry`, {}));
  const assign = useShopMutation((party: PartyChoice) =>
    http.put<{ state: OrderState; message: string | null }>(`/api/shop/orders/${row.id}/customer`, { party_id: party.id }),
  );
  const state = STATE[row.state];

  async function run(action: () => Promise<{ state: OrderState; message: string | null }>) {
    try {
      const r = await action();
      if (r.state !== "imported") await dialog.alert({ title: "Noch nicht übernommen", message: r.message ?? "" });
    } catch (err) {
      await dialog.alert({
        title: "Nicht übernommen",
        message: err instanceof ApiError ? (Object.values(err.fields)[0] ?? err.message) : String(err),
      });
    }
  }

  return (
    <tr className="border-t border-line-soft align-top">
      <td className="px-4 py-2 whitespace-nowrap">{row.ordered_at ? formatDate(row.ordered_at.slice(0, 10)) : "–"}</td>
      <td className="px-4 py-2">
        <span className="font-mono text-[12.5px]">{row.number ?? "–"}</span>
        <div className="text-[12px] text-muted">{row.connection_name}</div>
      </td>
      <td className="px-4 py-2">{row.customer_name ?? "–"}</td>
      <td className="px-4 py-2 text-right whitespace-nowrap tabular-nums">{row.total_gross ? formatMoney(row.total_gross) : "–"}</td>
      <td className="px-4 py-2 text-[13px]">
        {SHOP_STATE[row.shop_state ?? ""] ?? row.shop_state ?? "–"}
        {row.payment_state && <div className="text-muted">{PAYMENT[row.payment_state] ?? row.payment_state}</div>}
      </td>
      <td className="px-4 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={state.tone}>{state.label}</Badge>
          {row.order_id && (
            <Link to={`/auftraege/${row.order_id}`}>
              {row.order_number ?? "Entwurf"}
              {row.order_status && row.order_number && ` · ${ORDER_STATUS[row.order_status] ?? row.order_status}`}
            </Link>
          )}
          {row.status_pushed_at && <span className="text-[12px] text-muted">erledigt gemeldet</span>}
        </div>
        {row.message && <div className={`mt-1 text-[12.5px] ${row.state === "skipped" ? "text-muted" : "text-warn-text"}`}>{row.message}</div>}
        {canWrite && row.state === "review" && (
          <div className="mt-2 flex flex-col gap-2">
            {choosing ? (
              <div className="max-w-[360px]">
                <PartyPicker
                  label="Kunde für diese Bestellung"
                  value={null}
                  only="customer"
                  onChange={(party) => {
                    if (party) void run(() => assign.mutateAsync(party)).then(() => setChoosing(false));
                  }}
                />
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => void run(() => retry.mutateAsync(undefined))} disabled={retry.isPending}>
                  Erneut versuchen
                </Button>
                <Button variant="ghost" onClick={() => setChoosing(true)}>
                  Kunden zuordnen
                </Button>
              </div>
            )}
          </div>
        )}
      </td>
    </tr>
  );
}
