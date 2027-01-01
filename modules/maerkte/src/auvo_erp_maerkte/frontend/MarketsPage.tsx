import { Plus } from "lucide-react";
import { useState } from "react";

import { Badge, Button, Card, CardTitle, ErrorBox, formatDate, formatMoney, Link, useCan, useNavigate } from "@auvo/core";

import { type Market, useAccount, useMarkets } from "./api";
import { Hint } from "./Hint";
import { MarketForm } from "./MarketForm";

export function days(m: Pick<Market, "date_from" | "date_to">): string {
  return m.date_from === m.date_to ? formatDate(m.date_from) : `${formatDate(m.date_from)} bis ${formatDate(m.date_to)}`;
}

/** Alle Märkte, der neueste zuerst. */
export function MarketsPage() {
  const canWrite = useCan("maerkte.write");
  const navigate = useNavigate();
  const markets = useMarkets();
  const account = useAccount();
  const [adding, setAdding] = useState(false);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Märkte</h1>
          <p className="mt-1 mb-0 text-muted">Am Stand kassierst du in der App PayPal POS, hier landen die Verkäufe.</p>
        </div>
        {canWrite && !adding && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={15} aria-hidden="true" /> Neuer Markt
          </Button>
        )}
      </div>
      {account.data?.connected === false && canWrite && (
        <Hint tone="info">
          PayPal POS ist noch nicht verbunden. <Link to="/maerkte/verbindung">Jetzt verbinden</Link>
        </Hint>
      )}
      {adding && (
        <Card className="flex flex-col gap-3">
          <CardTitle title="Neuer Markt" />
          <MarketForm onDone={(m) => void navigate(`/maerkte/${m.id}`)} onCancel={() => setAdding(false)} />
        </Card>
      )}
      <ErrorBox message={markets.error?.message} />
      {markets.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {markets.data?.length === 0 && !adding && (
        <Card>
          <p className="m-0 text-muted">Noch kein Markt angelegt.</p>
        </Card>
      )}
      {!!markets.data?.length && (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[560px] border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[12px] text-muted">
                <th className="py-1.5 pr-3 font-semibold">Markt</th>
                <th className="py-1.5 pr-3 font-semibold">Tage</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Verkäufe</th>
                <th className="py-1.5 text-right font-semibold">Umsatz</th>
              </tr>
            </thead>
            <tbody>
              {markets.data.map((m) => (
                <tr key={m.id} className="border-t border-line-soft align-top">
                  <td className="py-2 pr-3">
                    <Link to={`/maerkte/${m.id}`}>{m.name}</Link>
                    {m.location && <div className="text-[12px] text-muted">{m.location}</div>}
                    {m.open_lines > 0 && <Badge tone="warn">{m.open_lines} zuzuordnen</Badge>}
                  </td>
                  <td className="py-2 pr-3">{days(m)}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">{m.fetched_at ? m.totals.count : "–"}</td>
                  <td className="py-2 text-right font-semibold tabular-nums">{m.fetched_at ? formatMoney(m.totals.amount) : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
