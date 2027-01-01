import { formatDate, formatMoney, Link, StatTile, type WidgetProps, YearBars } from "@auvo/core";

import { changePercent, type DashboardProfit, useDashboardProfit } from "./api";

const MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];

function comparison(s: DashboardProfit) {
  if (s.previous_profit == null) return "Vorjahreszeitraum ohne Zahlungen";
  const pct = changePercent(s.profit, s.previous_profit);
  const prev = `Vorjahreszeitraum ${formatMoney(s.previous_profit)}`;
  return pct == null ? prev : `${pct >= 0 ? "+" : "−"}${Math.abs(pct)} % · ${prev}`;
}

/** Widget „Gewinn im laufenden Jahr“: Zwischenstand der EÜR vom 1.1. bis heute (ohne Jahreswerte
 *  von Hand), Vergleich mit dem Vorjahreszeitraum, Gewinn je Monat (Verluste nach unten). */
export function ProfitWidget({ config, w }: WidgetProps) {
  const compare = config.compare !== false;
  const months = config.months !== false;
  const q = useDashboardProfit();
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const s = q.data;
  const loss = s.profit.startsWith("-");
  return (
    <div className="flex flex-col gap-3">
      {s.preliminary && (
        <p className="m-0 text-[12.5px] text-warn-text">
          Vorläufig: {s.open_checks === 1 ? "1 Prüfung offen" : `${s.open_checks} Prüfungen offen`} –{" "}
          <Link to="/buchhaltung">zur EÜR</Link>
        </p>
      )}
      <div className={`grid gap-2.5 ${w >= 6 ? "grid-cols-3" : "grid-cols-1"}`}>
        <StatTile
          label={loss ? `Verlust ${s.year}` : `Gewinn ${s.year}`}
          value={formatMoney(s.profit)}
          hint={compare ? comparison(s) : `bis ${formatDate(s.date_to)}`}
          tone={loss ? "warn" : "normal"}
          to="/buchhaltung"
        />
        {w >= 6 && <StatTile label="Einnahmen" value={formatMoney(s.income)} hint="Summe Betriebseinnahmen" />}
        {w >= 6 && <StatTile label="Ausgaben" value={formatMoney(s.expenses)} hint="Summe Betriebsausgaben" />}
      </div>
      {months && s.months.length > 0 && (
        <YearBars
          label={`Gewinn je Monat ${s.year}`}
          format={(v) => formatMoney(String(v))}
          data={s.months.map((m) => ({ label: MONTHS[Number(m.month.slice(5, 7)) - 1], value: Number(m.profit) }))}
        />
      )}
      <p className="m-0 text-[12px] text-faint">
        Zwischenstand {formatDate(s.date_from)} bis {formatDate(s.date_to)}, ohne Jahreswerte von Hand (z. B. AfA).
      </p>
    </div>
  );
}
