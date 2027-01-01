import { CATEGORY_LABEL, type AuditEntry } from "../../api/audit";

const fmt = (iso: string) => new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "medium" });

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v === "boolean") return v ? "ja" : "nein";
  if (Array.isArray(v)) return v.length ? v.map(show).join(", ") : "–";
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)) return fmt(v);
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** Änderungen eines Eintrags: Feld: alt → neu, bzw. hinzugefügt/entfernt. */
export function Changes({ changes }: { changes: AuditEntry["changes"] }) {
  if (!changes) return null;
  return (
    <dl className="mt-1.5 mb-0 grid grid-cols-[minmax(90px,max-content)_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-[12.5px]">
      {Object.entries(changes).map(([field, value]) => {
        let text: string;
        if (Array.isArray(value) && value.length === 2) {
          text = value[0] === null ? show(value[1]) : `${show(value[0])} → ${show(value[1])}`;
        } else if (value && typeof value === "object") {
          const d = value as { hinzugefügt?: string[]; entfernt?: string[] };
          text = [
            d.hinzugefügt?.length ? `+ ${d.hinzugefügt.join(", ")}` : "",
            d.entfernt?.length ? `− ${d.entfernt.join(", ")}` : "",
          ]
            .filter(Boolean)
            .join("  ");
        } else text = show(value);
        return (
          <div key={field} className="contents">
            <dt className="text-muted">{field}</dt>
            <dd className="m-0 break-words text-soft">{text}</dd>
          </div>
        );
      })}
    </dl>
  );
}

/** Liste von Protokolleinträgen (Protokollseite und Verlauf). */
export function AuditEntries({ items, compact }: { items: AuditEntry[]; compact?: boolean }) {
  if (items.length === 0) return <p className="m-0 text-muted">Keine Einträge.</p>;
  return (
    <ol className="m-0 list-none p-0">
      {items.map((e) => (
        <li key={e.id} className="border-b border-line-soft py-2.5 last:border-0">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span className="font-semibold">{e.summary}</span>
            <time dateTime={e.occurred_at} className="whitespace-nowrap text-[12.5px] text-muted">
              {fmt(e.occurred_at)}
            </time>
          </div>
          <div className="text-[12.5px] text-muted">
            {e.actor_label ?? "unbekannt"}
            {!compact && ` · ${CATEGORY_LABEL[e.category]}`}
            {!compact && e.ip && ` · ${e.ip}`}
          </div>
          <Changes changes={e.changes} />
        </li>
      ))}
    </ol>
  );
}
