import { Check, Undo2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { type FlowDoc, type HiddenOpenEnd, useHiddenOpenEnds, useHideOpenEnd, useOpenEnds } from "../api/flow";
import { useDialog } from "../components/dialog";
import { IconButton } from "../components/ui";
import { formatDate, formatMoney } from "../lines/calc";
import type { WidgetProps } from "./types";

export const OPEN_ENDS_SINCE = "2026-01-01";

/** Was liegen geblieben ist: erledigt, aber nicht berechnet; geliefert, aber ohne Rechnung … */
export function OpenEndsWidget({ config }: WidgetProps) {
  const since = /^\d{4}-\d{2}-\d{2}$/.test(String(config.since)) ? String(config.since) : OPEN_ENDS_SINCE;
  const limit = Math.min(Math.max(Number(config.count) || 5, 1), 20);
  const q = useOpenEnds(since, limit);
  const dialog = useDialog();
  const { hide, restore } = useHideOpenEnd();
  const [showHidden, setShowHidden] = useState(false);
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error.message}</p>;
  const { groups = [], failed = [], hidden = 0 } = q.data ?? {};
  const error = hide.error ?? restore.error;

  async function settle(rule: string, label: string, d: FlowDoc) {
    const reason = await dialog.prompt({
      title: "Passt so?",
      message: `„${label}“ erscheint für ${docName(d)} nicht mehr. Am Beleg ändert sich nichts.`,
      label: "Grund (freiwillig)",
      confirmLabel: "Passt so",
      minLength: 0,
      maxLength: 200,
    });
    if (reason !== null) hide.mutate({ rule, doc_id: d.id, reason: reason || null });
  }

  return (
    <div className="flex flex-col gap-3">
      {groups.length === 0 && failed.length === 0 && (
        <p className="m-0 text-muted">Nichts offen, gesucht ab {formatDate(since)}.</p>
      )}
      {groups.map((g) => (
        <section key={g.key}>
          <h3 className="m-0 text-[13px] font-semibold">
            {g.label} <span className="font-normal text-warn-text tabular-nums">{g.total}</span>
          </h3>
          <ul className="m-0 list-none p-0">
            {g.docs.map((d) => (
              <Row key={d.id} doc={d}>
                {g.can_hide && (
                  <IconButton label={`Passt so: ${docName(d)}`} onClick={() => void settle(g.key, g.label, d)}>
                    <Check size={15} aria-hidden="true" />
                  </IconButton>
                )}
              </Row>
            ))}
          </ul>
          {g.total > g.docs.length && <p className="m-0 pt-1 text-[12.5px] text-muted">und {g.total - g.docs.length} weitere, älteste zuerst</p>}
        </section>
      ))}
      {failed.length > 0 && <p className="m-0 text-[12.5px] text-warn-text">Nicht geprüft: {failed.join(", ")}</p>}
      {error && (
        <p role="alert" className="m-0 text-[12.5px] text-warn-text">
          {error.message}
        </p>
      )}
      {hidden > 0 && (
        <div>
          <button
            type="button"
            aria-expanded={showHidden}
            onClick={() => setShowHidden(!showHidden)}
            className="border-0 bg-transparent p-0 text-[12.5px] text-muted underline hover:text-text"
          >
            {showHidden ? "Ausgeblendete verbergen" : "Ausgeblendete"}
          </button>
          {showHidden && <Hidden onRestore={(h) => restore.mutate({ rule: h.rule, doc_id: h.doc.id })} />}
        </div>
      )}
    </div>
  );
}

const docName = (d: FlowDoc) => d.number ?? d.subtitle ?? d.label;

function Hidden({ onRestore }: { onRestore: (h: HiddenOpenEnd) => void }) {
  const q = useHiddenOpenEnds(true);
  if (q.isLoading) return <p className="m-0 pt-1 text-[12.5px] text-muted">Lädt …</p>;
  if (q.isError) return <p className="m-0 pt-1 text-[12.5px] text-warn-text">Nicht verfügbar: {q.error.message}</p>;
  if (!q.data?.length) return <p className="m-0 pt-1 text-[12.5px] text-muted">Alles Ausgeblendete hat sich erledigt.</p>;
  return (
    <ul className="m-0 list-none p-0">
      {q.data.map((h) => (
        <Row
          key={h.rule + h.doc.id}
          doc={h.doc}
          note={[h.label, h.reason, [h.hidden_by, formatDate(h.hidden_at.slice(0, 10))].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}
        >
          {h.can_restore && (
            <IconButton label={`Wieder anzeigen: ${docName(h.doc)}`} onClick={() => onRestore(h)}>
              <Undo2 size={15} aria-hidden="true" />
            </IconButton>
          )}
        </Row>
      ))}
    </ul>
  );
}

function Row({ doc: d, note, children }: { doc: FlowDoc; note?: string; children: ReactNode }) {
  return (
    <li className="flex items-center gap-2 border-b border-line-soft py-1 last:border-0">
      <div className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-3">
        <Link to={d.path} className="min-w-0 truncate text-text no-underline hover:underline">
          <span className="font-mono text-[12.5px] text-muted">{d.number ?? d.status}</span> {d.subtitle}
        </Link>
        <span className="shrink-0 text-[12.5px] text-muted tabular-nums">
          {[d.day && formatDate(d.day), d.amount !== null && formatMoney(d.amount) + (d.net ? " netto" : "")].filter(Boolean).join(" · ")}
        </span>
        {note && <span className="w-full text-[12px] text-muted">{note}</span>}
      </div>
      {children}
    </li>
  );
}
