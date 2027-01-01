import type { ReactNode } from "react";

import type { ModuleStatus } from "../api/client";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <section className={`border border-line bg-card p-5 ${className}`}>
      {children}
    </section>
  );
}

export function CardTitle({ title, sub }: { title: string; sub?: string }) {
  return (
    <div>
      <h2 className="m-0 text-[15px] font-semibold">{title}</h2>
      {sub && <p className="mt-0.5 mb-0 text-[12.5px] text-muted">{sub}</p>}
    </div>
  );
}

const STATUS: Record<ModuleStatus, { label: string; cls: string }> = {
  active: { label: "Aktiv", cls: "border-good text-good-text bg-good-bg" },
  disabled: { label: "Deaktiviert", cls: "border-line text-muted bg-head" },
  error: { label: "Fehler", cls: "border-warn text-warn-text bg-warn-bg" },
};

export function StatusPill({ status }: { status: ModuleStatus }) {
  const s = STATUS[status];
  return (
    <span
      className={`inline-block whitespace-nowrap border px-2.5 py-0.5 text-[11.5px] font-semibold ${s.cls}`}
    >
      {s.label}
    </span>
  );
}

export function Bar({ value, color = "bg-accent" }: { value: number; color?: string }) {
  const pct = Math.max(0, Math.min(100, value));
  return (
    <div aria-hidden="true" className="mt-3 h-[5px] overflow-hidden bg-line">
      <div className={`h-full ${color}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Kleiner Knopf nur mit Symbol (Beschriftung als aria-label und Tooltip). */
/**
 * Aussehen eines Tabs (Seiten-Tabs, Tabs der Detailseiten): der aktive als getönte Fläche in der
 * Akzentfarbe, ohne Unterstrich.
 */
export function tabStyle(on: boolean): string {
  return `px-3.5 py-1.5 text-[13.5px] no-underline transition-colors ${
    on ? "bg-accent/12 font-semibold text-accent" : "text-muted hover:bg-card hover:text-text"
  }`;
}

/** Leiste für Tabs: Abstand und Trennlinie darunter. */
export const TAB_BAR = "flex flex-wrap gap-1 border-b border-line-soft pb-2";

export function IconButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="border border-transparent p-1.5 text-faint hover:border-line hover:text-text"
    >
      {children}
    </button>
  );
}
