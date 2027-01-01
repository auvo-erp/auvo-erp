import { Pencil, RefreshCw, Trash2, X } from "lucide-react";
import { useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  DetailTabs,
  ErrorBox,
  FilterChips,
  formatDate,
  formatMoney,
  formatNumber,
  IconButton,
  Link,
  StatTile,
  useCan,
  useDialog,
  useNavigate,
  useParams,
} from "@auvo/core";

import { assignLine, deleteMarket, errorText, fetchSales, type Line, type MarketDetail, type Sale, useMarket, useMarketMutation } from "./api";
import { AssignLine } from "./AssignLine";
import { Closing } from "./Closing";
import { Hint } from "./Hint";
import { MarketForm } from "./MarketForm";
import { days } from "./MarketsPage";
import { Preparation } from "./Preparation";

const time = (value: string) => new Date(value).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });

export function paidWith(s: Sale): string {
  const ways = [
    [s.cash, "bar"],
    [s.card, "Karte"],
    [s.other, "andere"],
  ].filter(([amount]) => Number(amount) !== 0);
  if (ways.length < 2) return ways[0]?.[1] ?? "–";
  return ways.map(([amount, label]) => `${label} ${formatMoney(amount)}`).join(", ");
}

/** Ein Markt: Verkäufe holen, Umsatz je Tag, offene Zeilen zuordnen, alle Verkäufe. */
export function MarketPage() {
  const { id = "" } = useParams();
  const { data: market, error, isLoading } = useMarket(id);
  if (isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (!market) return <ErrorBox message={error?.message ?? "Markt nicht gefunden"} />;
  return <MarketView market={market} />;
}

function MarketView({ market }: { market: MarketDetail }) {
  const canWrite = useCan("maerkte.write");
  const dialog = useDialog();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fetching = useMarketMutation(fetchSales);
  const remove = useMarketMutation(deleteMarket);

  async function load() {
    setMessage(null);
    setNotice(null);
    try {
      const { added, warning } = await fetching.mutateAsync(market.id);
      setNotice(added === 0 ? "Keine neuen Verkäufe." : added === 1 ? "1 neuer Verkauf übernommen." : `${added} neue Verkäufe übernommen.`);
      setMessage(warning);
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  async function del() {
    const ok = await dialog.confirm({
      title: `Markt „${market.name}“ löschen?`,
      message: market.sales.length
        ? "Die übernommenen Verkäufe und ihre Zuordnungen werden hier mit gelöscht. In PayPal POS bleiben sie."
        : "Es sind noch keine Verkäufe übernommen.",
      confirmLabel: "Löschen",
    });
    if (!ok) return;
    try {
      await remove.mutateAsync(market.id);
      void navigate("/maerkte");
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/maerkte", label: "Märkte" }}
        title={market.name}
        badges={market.open_lines > 0 ? <Badge tone="warn">{market.open_lines} zuzuordnen</Badge> : undefined}
        actions={
          canWrite && (
            <>
              <Button variant="primary" disabled={fetching.isPending} onClick={() => void load()}>
                <RefreshCw size={15} aria-hidden="true" /> {fetching.isPending ? "Holt …" : "Verkäufe holen"}
              </Button>
              <IconButton label="Markt bearbeiten" onClick={() => setEditing(true)}>
                <Pencil size={15} aria-hidden="true" />
              </IconButton>
              <IconButton label="Markt löschen" onClick={() => void del()}>
                <Trash2 size={15} aria-hidden="true" />
              </IconButton>
            </>
          )
        }
      />
      <p className="m-0 text-muted">
        {days(market)}
        {market.location && ` · ${market.location}`}
        {market.fetched_at && ` · zuletzt geholt ${formatDate(market.fetched_at.slice(0, 10))}, ${time(market.fetched_at)} Uhr`}
      </p>
      {market.note && !editing && <p className="m-0 whitespace-pre-wrap">{market.note}</p>}
      <ErrorBox message={message} />
      {notice && <Hint tone="good">{notice}</Hint>}
      {editing && (
        <Card className="flex flex-col gap-3">
          <CardTitle title="Markt ändern" />
          <MarketForm market={market} onDone={() => setEditing(false)} onCancel={() => setEditing(false)} />
        </Card>
      )}

      <DetailTabs
        label="Bereiche des Markts"
        tabs={[
          { key: "vorbereitung", label: "Vorbereitung", render: () => <Preparation market={market} /> },
          { key: "verkaeufe", label: "Verkäufe", count: market.totals.count, render: () => <Sales market={market} canWrite={canWrite} /> },
          { key: "abschluss", label: "Abschluss", render: () => <Closing market={market} /> },
        ]}
      />
    </div>
  );
}

function Sales({ market, canWrite }: { market: MarketDetail; canWrite: boolean }) {
  const t = market.totals;
  if (market.sales.length === 0)
    return (
      <Card>
        <p className="m-0 text-muted">Noch keine Verkäufe übernommen.</p>
      </Card>
    );
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile
          label="Umsatz"
          value={formatMoney(t.amount)}
          hint={`${t.count} Verkäufe${t.refunds ? `, ${t.refunds} Erstattungen` : ""}`}
        />
        <StatTile label="Bar" value={formatMoney(t.cash)} />
        <StatTile label="Karte" value={formatMoney(t.card)} />
        {Number(t.other) !== 0 ? (
          <StatTile label="Andere Zahlung" value={formatMoney(t.other)} hint="z. B. Gutschein" />
        ) : (
          <StatTile label="Je Verkauf" value={t.count ? formatMoney(Number(t.amount) / t.count) : "–"} hint="im Durchschnitt" />
        )}
      </div>
      <DaysCard market={market} />
      {canWrite && market.open_lines > 0 && <OpenLines sales={market.sales} />}
      <SalesCard market={market} canWrite={canWrite} />
    </div>
  );
}

function DaysCard({ market }: { market: MarketDetail }) {
  return (
    <Card className="flex flex-col gap-3 overflow-x-auto">
      <CardTitle title="Je Tag" />
      <table className="w-full min-w-[420px] border-collapse text-[13px]">
        <thead>
          <tr className="text-left text-[12px] text-muted">
            <th className="py-1.5 pr-3 font-semibold">Tag</th>
            <th className="py-1.5 pr-3 text-right font-semibold">Verkäufe</th>
            <th className="py-1.5 pr-3 text-right font-semibold">Bar</th>
            <th className="py-1.5 pr-3 text-right font-semibold">Karte</th>
            <th className="py-1.5 text-right font-semibold">Umsatz</th>
          </tr>
        </thead>
        <tbody>
          {market.days.map((d) => (
            <tr key={d.day} className="border-t border-line-soft tabular-nums">
              <td className="py-2 pr-3">{formatDate(d.day)}</td>
              <td className="py-2 pr-3 text-right">{d.count}</td>
              <td className="py-2 pr-3 text-right">{formatMoney(d.cash)}</td>
              <td className="py-2 pr-3 text-right">{formatMoney(d.card)}</td>
              <td className="py-2 text-right font-semibold">{formatMoney(d.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function OpenLines({ sales }: { sales: Sale[] }) {
  // je Produkt der App nur eine Zeile zeigen, die übrigen gehen mit
  const seen = new Set<string>();
  const rows = sales.flatMap((s) =>
    s.lines.filter((l) => l.assignment === "open").map((l) => ({ line: l, when: `${formatDate(s.day)}, ${time(s.sold_at)} Uhr, Beleg ${s.number ?? "–"}` })),
  );
  const shown = rows.filter(({ line }) => {
    const key = line.comment || line.same_open === 0 ? line.id : `${line.name}|${line.same_open}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  return (
    <Card>
      <CardTitle title="Artikel zuordnen" sub="Damit der Bestand stimmt. „Ohne Artikel“ passt für freie Beträge, „Anzahlung“ für bestellte Ware." />
      <ul className="m-0 mt-2 list-none p-0">
        {shown.map(({ line, when }) => (
          <AssignLine key={line.id} line={line} when={when} />
        ))}
      </ul>
    </Card>
  );
}

function SalesCard({ market, canWrite }: { market: MarketDetail; canWrite: boolean }) {
  const [day, setDay] = useState<string | undefined>(undefined);
  const sales = market.sales.filter((s) => !day || s.day === day);
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Verkäufe" />
      {market.days.length > 1 && (
        <FilterChips
          label="Tag"
          options={[{ value: undefined, label: "Alle" }, ...market.days.map((d) => ({ value: d.day, label: formatDate(d.day) }))]}
          value={day}
          onChange={setDay}
        />
      )}
      <ul className="m-0 list-none p-0">
        {sales.map((s) => (
          <li key={s.id} className="flex flex-col gap-1 border-t border-line-soft py-2 text-[13px]">
            <div className="flex flex-wrap items-center justify-between gap-x-4">
              <span className="text-muted">
                {formatDate(s.day)}, {time(s.sold_at)} Uhr · Beleg {s.number ?? "–"} · {paidWith(s)} {s.refund && <Badge tone="warn">Erstattung</Badge>}
              </span>
              <span className="font-semibold tabular-nums">{formatMoney(s.amount)}</span>
            </div>
            {s.lines.map((l) => (
              <SaleLine key={l.id} line={l} canWrite={canWrite} />
            ))}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function SaleLine({ line, canWrite }: { line: Line; canWrite: boolean }) {
  const release = useMarketMutation(assignLine);
  return (
    <div className="flex flex-wrap items-center gap-x-2">
      <span>
        {formatNumber(line.quantity)} × {line.name}
        {line.comment && <span className="text-muted"> · {line.comment}</span>}
      </span>
      {line.assignment === "open" && <Badge tone="warn">offen</Badge>}
      {line.assignment === "none" && <span className="text-muted">ohne Artikel</span>}
      {line.item_id && (
        <Link to={`/artikel/${line.item_id}`} className="text-[12.5px]">
          {line.item_number ? `${line.item_number} ${line.item_name}` : "gelöschter Artikel"}
        </Link>
      )}
      {line.assignment === "deposit" && (
        <Link to={`/rechnungen/${line.invoice_id}`} className="text-[12.5px]">
          {line.invoice_number ? `Anzahlung ${line.invoice_number}` : "Anzahlung, Zahlung in der Rechnung entfernt"}
        </Link>
      )}
      {line.stock_booked && <span className="text-[12.5px] text-muted">abgebucht</span>}
      {canWrite && line.assignment !== "open" && !line.stock_booked && (
        <IconButton
          label={`Zuordnung von ${line.name} lösen`}
          onClick={() => release.mutate({ id: line.id, body: { assignment: "open", item_id: null, same: false } })}
        >
          <X size={14} aria-hidden="true" />
        </IconButton>
      )}
    </div>
  );
}
