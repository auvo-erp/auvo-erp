import { Component, type ReactNode, Suspense, useState } from "react";
import { Link } from "react-router";

import { can, useMe } from "../api/auth";
import { installedPartyStats, type ModulePartyCard } from "../modules";
import { Card, CardTitle } from "./ui";

/** Fängt Fehler der Kennzahlen eines Moduls ab; die übrigen Kacheln bleiben sichtbar. */
class StatsBoundary extends Component<{ module: string; children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <StatTile label={`Modul ${this.props.module}`} value="–" hint="Kennzahlen nicht verfügbar" tone="warn" />
      );
    }
    return this.props.children;
  }
}

/** Kennzahlen der Module, die dieser Benutzer sieht (aktives Modul, Recht). */
export function useVisiblePartyStats(stats?: ModulePartyCard[]): ModulePartyCard[] {
  const me = useMe().data;
  return (stats ?? installedPartyStats()).filter((s) => me?.modules.includes(s.module) && can(me, s.permission));
}

/** Karte „Kennzahlen“ oben in der Kundenakte; Kacheln kommen aus den Modulen (`partyStats`). */
export function PartyStatsCard({ partyId, stats }: { partyId: string; stats?: ModulePartyCard[] }) {
  const shown = useVisiblePartyStats(stats);
  if (shown.length === 0) return null;
  return (
    <Card>
      <CardTitle title="Kennzahlen" />
      <div className="mt-3 grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-3">
        {shown.map(({ key, module, Component: Stats }) => (
          <StatsBoundary key={key} module={module}>
            <Suspense fallback={<StatTile label="Lädt …" value="" />}>
              <Stats partyId={partyId} />
            </Suspense>
          </StatsBoundary>
        ))}
      </div>
    </Card>
  );
}

type StatTileProps = {
  label: string;
  value: ReactNode;
  /** kleine Zeile unter dem Wert, z. B. „3 Rechnungen“ */
  hint?: ReactNode;
  /** „warn“ hebt hervor (z. B. Überfälliges); immer mit Text, nie nur Farbe */
  tone?: "normal" | "warn" | "good";
  /** Link auf eine gefilterte Liste */
  to?: string;
  /** Kachel über zwei Spalten (z. B. Diagramm) */
  wide?: boolean;
  children?: ReactNode;
};

const TONE: Record<NonNullable<StatTileProps["tone"]>, string> = {
  normal: "text-text",
  warn: "text-warn-text",
  good: "text-good-text",
};

/** Eine Kennzahl in der Karte „Kennzahlen“ (für Module in `@auvo/core`). */
export function StatTile({ label, value, hint, tone = "normal", to, wide, children }: StatTileProps) {
  const body = (
    <>
      <div className="text-[12px] font-semibold text-muted">{label}</div>
      <div className={`mt-1 text-xl font-semibold tabular-nums ${TONE[tone]}`}>{value}</div>
      {hint && <div className="mt-0.5 text-[12px] text-faint">{hint}</div>}
      {children}
    </>
  );
  const cls = `border border-line-soft bg-head px-3.5 py-3 ${wide ? "sm:col-span-2" : ""}`;
  if (to) {
    return (
      <Link to={to} className={`${cls} block text-inherit no-underline hover:border-line hover:bg-card-hover`}>
        {body}
      </Link>
    );
  }
  return <div className={cls}>{body}</div>;
}

export type BarValue = { label: string; value: number; note?: string };

/**
 * Kleines Balkendiagramm (eine Reihe, z. B. Umsatz je Jahr) für eine `StatTile`.
 * Negative Werte (z. B. Verlust eines Monats) zeigen seit 0.33 als Balken nach unten in der
 * Warnfarbe, unter einer Nulllinie; für Screenreader gibt es die Werte als Tabelle.
 */
function barClass(value: number, shown: boolean) {
  if (value < 0) return shown ? "bg-warn" : "bg-warn/45";
  return shown ? "bg-accent" : "bg-accent/45";
}

/** Höhe und Lage eines Balkens: positive über, negative unter der Nulllinie, null als Strich. */
function barStyle(value: number, range: number, zero: number) {
  if (range <= 0 || value === 0) return { top: `calc(${zero}% - 2px)`, height: "2px" };
  const height = Math.max(4, (Math.abs(value) / range) * 100);
  // Mindesthöhe 4 %, aber nie über den Rand hinaus
  if (value > 0) {
    const h = Math.min(height, zero);
    return { top: `${zero - h}%`, height: `${h}%` };
  }
  return { top: `${zero}%`, height: `${Math.min(height, 100 - zero)}%` };
}

export function YearBars({ data, format, label }: { data: BarValue[]; format: (v: number) => string; label: string }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(0, ...data.map((d) => d.value));
  const min = Math.min(0, ...data.map((d) => d.value));
  const range = max - min;
  // Nulllinie in Prozent von oben; ohne negative Werte ganz unten wie bisher
  const zero = range > 0 ? (max / range) * 100 : 100;
  const shown = active ?? data.length - 1;
  return (
    <div className="mt-2">
      <div className="h-4 text-[12px] text-muted tabular-nums" aria-hidden="true">
        {data[shown] && `${data[shown].label}: ${format(data[shown].value)}${data[shown].note ? ` (${data[shown].note})` : ""}`}
      </div>
      <div className="relative mt-1 flex h-16 gap-0.5" aria-hidden="true" onMouseLeave={() => setActive(null)}>
        {min < 0 && <div className="absolute inset-x-0 h-px bg-line" style={{ top: `${zero}%` }} />}
        {data.map((d, i) => (
          <div
            key={d.label}
            className="relative h-full flex-1 cursor-default px-px"
            onMouseEnter={() => setActive(i)}
            title={`${d.label}: ${format(d.value)}`}
          >
            <div data-testid="bar" className={`absolute inset-x-px ${barClass(d.value, i === shown)}`} style={barStyle(d.value, range, zero)} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex gap-0.5 text-[11px] text-faint" aria-hidden="true">
        {data.map((d) => (
          <span key={d.label} className="flex-1 text-center">
            {d.label}
          </span>
        ))}
      </div>
      <table className="sr-only">
        <caption>{label}</caption>
        <tbody>
          {data.map((d) => (
            <tr key={d.label}>
              <th scope="row">{d.label}</th>
              <td>
                {format(d.value)}
                {d.note ? ` (${d.note})` : ""}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
