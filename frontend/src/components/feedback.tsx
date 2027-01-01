import { type ReactNode, useEffect, useSyncExternalStore } from "react";

import { Button } from "./form";

/**
 * Status-Badges und Hinweise (seit 0.35).
 *
 * `<Badge tone="good">Bezahlt</Badge>`; Module legen je Status Ton und Text fest, z. B.
 * `const TONE: Record<Status, BadgeTone> = { draft: "neutral", paid: "good", … }`.
 */
export type BadgeTone = "neutral" | "info" | "good" | "warn" | "accent" | "cancelled";

const TONES: Record<BadgeTone, string> = {
  neutral: "border-line text-muted bg-head",
  info: "border-info-line text-blue bg-info-bg",
  good: "border-good text-good-text bg-good-bg",
  warn: "border-warn text-warn-text bg-warn-bg",
  accent: "border-accent text-accent bg-head",
  cancelled: "border-line text-muted bg-head line-through",
};

export function Badge({ tone = "neutral", title, children }: { tone?: BadgeTone; title?: string; children: ReactNode }) {
  return (
    <span
      title={title}
      className={`inline-block whitespace-nowrap border px-2.5 py-0.5 text-[11.5px] font-semibold ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

// ---------- Hinweise ----------

/** Hinweisleiste über einer Seite (z. B. „Bestand jetzt −2“), mit „OK“ zum Schließen. */
export function NoticeBar({ notices, onDismiss }: { notices: string[]; onDismiss: () => void }) {
  if (notices.length === 0) return null;
  return (
    <div role="status" className="flex items-start justify-between gap-3 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
      <ul className="m-0 list-none p-0">
        {notices.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
      <Button variant="ghost" onClick={onDismiss}>
        OK
      </Button>
    </div>
  );
}

// Einmalige Hinweise je Bereich, z. B. vom Lager nach dem Speichern eines Auftrags: die Mutation
// legt sie mit `setNotices("auftraege", …)` ab, die Seite zeigt sie mit `<Notices scope="auftraege" />`.
const store = new Map<string, string[]>();
const listeners = new Set<() => void>();
const EMPTY: string[] = [];

export function setNotices(scope: string, notices: string[]) {
  if (notices.length) store.set(scope, notices);
  else store.delete(scope);
  for (const l of listeners) l();
}

export function useNotices(scope: string): string[] {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => store.get(scope) ?? EMPTY,
  );
}

/** Zeigt die Hinweise eines Bereichs, bis „OK“ oder die Seite verlassen wird. */
export function Notices({ scope }: { scope: string }) {
  const notices = useNotices(scope);
  useEffect(() => () => setNotices(scope, []), [scope]);
  return <NoticeBar notices={notices} onDismiss={() => setNotices(scope, [])} />;
}
