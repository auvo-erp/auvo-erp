import { Download } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  FilterChips,
  formatDate,
  formatMoney,
  formatSignedMoney,
  Link,
  saveBlob,
  Segmented,
  StatTile,
  useCan,
  useListParams,
  useMe,
} from "@auvo/core";

import { exportCsv, type OrderResult, type Period, useOrderResults, useReport } from "./api";
import { MinuteBars } from "./MinuteBars";
import { formatMinutes, range, RANGES, today } from "./time";

const TOP = 15;

/** Auswertung: Stunden nach Woche, Monat, Tätigkeit und Kunde; erledigte Aufträge geplant und gebraucht. */
export function ReportPage() {
  const { get, set } = useListParams();
  const key = RANGES.find((r) => r.key === get("zeitraum"))?.key ?? "monat";
  const period = range(key, today());
  const year = key.includes("jahr");
  const [unit, setUnit] = useState<"weeks" | "months" | null>(null);
  const shown = unit ?? (year ? "months" : "weeks");
  const canOrders = useCan("auftraege.read");
  const hasOrders = !!useMe().data?.modules.includes("auftraege") && canOrders;
  const report = useReport(period);
  const results = useOrderResults(period, hasOrders);
  const [message, setMessage] = useState<string | null>(null);
  const r = report.data;

  async function download() {
    setMessage(null);
    try {
      saveBlob(await exportCsv(period), `Zeiten_${period.since}_${period.until}.csv`);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-semibold tracking-tight">Zeiten auswerten</h1>
        <Button onClick={() => void download()} disabled={!r?.minutes}>
          <Download size={15} aria-hidden="true" /> CSV
        </Button>
      </div>
      <FilterChips
        label="Zeitraum"
        options={RANGES.map((x) => ({ value: x.key === "monat" ? undefined : x.key, label: x.label }))}
        value={key === "monat" ? undefined : key}
        onChange={(v) => set({ zeitraum: v })}
      />
      <ErrorBox message={message ?? report.error?.message ?? results.error?.message} />
      {report.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {r?.minutes === 0 && (
        <Card>
          <p className="m-0 text-muted">In diesem Zeitraum ist noch nichts erfasst.</p>
        </Card>
      )}
      {r && r.minutes > 0 && (
        <>
          <div className="grid gap-2.5 sm:grid-cols-3">
            <StatTile label="Stunden" value={formatMinutes(r.minutes)} hint={`${formatDate(period.since)} bis ${formatDate(period.until)}`} />
            <StatTile label="Mit Auftrag" value={formatMinutes(r.order_minutes)} hint={`${Math.round((r.order_minutes / r.minutes) * 100)} %`} />
            <StatTile label="Ohne Auftrag" value={formatMinutes(r.minutes - r.order_minutes)} hint="z. B. Büro, Angebote" />
          </div>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Card className="flex flex-col gap-3 lg:col-span-2">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <CardTitle title="Verlauf" />
                <Segmented
                  label="Verlauf nach"
                  value={shown}
                  options={[
                    { value: "weeks", label: "Wochen" },
                    { value: "months", label: "Monate" },
                  ]}
                  onChange={setUnit}
                />
              </div>
              <MinuteBars label="Verlauf" rows={r[shown].map((p) => ({ name: periodLabel(p, shown), minutes: p.minutes }))} />
            </Card>
            <Card className="flex flex-col gap-3">
              <CardTitle title="Nach Tätigkeit" />
              <MinuteBars label="Nach Tätigkeit" rows={r.activities} />
            </Card>
            <Card className="flex flex-col gap-3">
              <CardTitle title="Nach Kunde" sub={r.parties.length > TOP ? `die ${TOP} mit den meisten Stunden` : undefined} />
              <MinuteBars
                label="Nach Kunde"
                rows={r.parties.slice(0, TOP).map((p) => ({ ...p, to: p.id ? <Link to={`/kunden/${p.id}`}>{p.name}</Link> : undefined }))}
              />
            </Card>
          </div>
        </>
      )}
      {hasOrders && results.data && <OrdersCard orders={results.data.orders} hasRate={!!results.data.hourly_rate} />}
    </div>
  );
}

function periodLabel(p: Period, unit: "weeks" | "months"): string {
  if (unit === "weeks") return `Woche ab ${formatDate(p.start)}`;
  return new Date(`${p.start}T12:00:00`).toLocaleDateString("de-DE", { month: "long", year: "numeric" });
}

function OrdersCard({ orders, hasRate }: { orders: OrderResult[]; hasRate: boolean }) {
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Erledigte Aufträge"
        sub="Mit erfassten Zeiten, nach Auftragsdatum. Hilft, den nächsten Festpreis besser zu schätzen."
      />
      {!hasRate && <p className="m-0 text-[12.5px] text-warn-text">Gewinn oder Verlust erscheint, sobald dein Stundensatz eingetragen ist.</p>}
      {orders.length === 0 ? (
        <p className="m-0 text-muted">Keine erledigten Aufträge mit Zeiten in diesem Zeitraum.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[12px] text-muted">
                <th className="py-1.5 pr-3 font-semibold">Auftrag</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Geplant</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Gebraucht</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Wert</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Material</th>
                <th className="py-1.5 pr-3 text-right font-semibold">Gewinn</th>
                <th className="py-1.5 text-right font-semibold">Je Stunde</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id} className="border-t border-line-soft align-top tabular-nums">
                  <td className="py-2 pr-3">
                    <Link to={`/auftraege/${o.id}?tab=zeiten.zeiten`} className="font-mono text-[12.5px]">
                      {o.number}
                    </Link>{" "}
                    {o.party_name}
                    {o.subject && <div className="text-[12px] text-muted">{o.subject}</div>}
                  </td>
                  <td className="py-2 pr-3 text-right">{o.planned ? formatMinutes(o.planned) : "–"}</td>
                  <td className={`py-2 pr-3 text-right ${o.planned && o.minutes > o.planned ? "text-warn-text" : ""}`}>{formatMinutes(o.minutes)}</td>
                  <td className="py-2 pr-3 text-right">{formatMoney(o.value)}</td>
                  <td className="py-2 pr-3 text-right">
                    {o.material === null ? "–" : formatMoney(o.material)}
                    {o.missing_prices > 0 && <div className="text-[12px] text-warn-text">Preis fehlt</div>}
                  </td>
                  <td className={`py-2 pr-3 text-right font-semibold ${Number(o.profit) < 0 ? "text-warn-text" : ""}`}>
                    {o.profit === null ? "–" : formatSignedMoney(o.profit)}
                  </td>
                  <td className="py-2 text-right">{o.per_hour === null ? "–" : formatMoney(o.per_hour)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
