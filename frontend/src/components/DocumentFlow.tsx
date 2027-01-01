import { ChevronRight, Plus, TriangleAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";

import { type FlowDoc, type FlowStep, useDocumentFlow } from "../api/flow";
import { formatDate, formatMoney } from "../lines/calc";
import { Badge, type BadgeTone } from "./feedback";
import { Card, CardTitle } from "./ui";

const TEXT: Record<BadgeTone, string> = {
  neutral: "text-muted",
  info: "text-blue",
  good: "text-good-text",
  warn: "text-warn-text",
  accent: "text-accent",
  cancelled: "text-muted",
};

/**
 * Leiste über einem Beleg (seit 0.75): Angebot → Auftrag → … → Zahlung mit Nummer und Stand.
 * Fehlende Schritte sind blass oder bieten den nächsten Schritt an. `kind` ist die Belegart aus
 * `ctx.add_flow_kind`, z. B. "auftraege.order". Auf schmalen Bildschirmen seitlich schiebbar.
 */
export function FlowBar({ kind, id }: { kind: string; id: string }) {
  const steps = useDocumentFlow(kind, id).data?.steps;
  return steps?.length ? <Steps steps={steps} /> : null;
}

function Steps({ steps }: { steps: FlowStep[] }) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    // aktuellen Schritt ins Bild schieben, ohne die Seite zu bewegen
    const own = list.current?.querySelector<HTMLElement>('[aria-current="step"]');
    if (own && list.current) list.current.scrollLeft = own.offsetLeft - 24;
  }, []);
  return (
    <nav aria-label="Belegfluss">
      <ol ref={list} className="relative m-0 flex list-none overflow-x-auto border border-line bg-card p-0">
        {steps.map((s, i) => (
          <li
            key={s.key}
            aria-current={s.current ? "step" : undefined}
            className={`flex min-w-[132px] flex-[1_0_auto] items-center ${s.current ? "bg-accent-bg" : ""}`}
          >
            {i > 0 && <ChevronRight size={14} aria-hidden="true" className="shrink-0 text-faint" />}
            <Step step={s} />
          </li>
        ))}
      </ol>
    </nav>
  );
}

function Step({ step: s }: { step: FlowStep }) {
  const head = (
    <span className="text-[12px] whitespace-nowrap">
      <span className={s.path || s.action ? "font-semibold" : ""}>{s.label}</span>
      {s.number && <span className="ml-1.5 font-mono text-[11.5px] text-muted">{s.number}</span>}
      {s.more > 0 && (
        <span className="ml-1 text-muted" title={`${s.more} weitere`}>
          +{s.more}
        </span>
      )}
    </span>
  );
  const box = "flex min-w-0 flex-1 flex-col px-3 py-2";
  if (s.action) {
    return (
      <div className={box}>
        {s.path ? (
          <Link to={s.path} className="flex min-w-0 text-text no-underline hover:underline">
            {head}
          </Link>
        ) : (
          head
        )}
        <Link to={s.action.path} className="inline-flex items-center gap-1 text-[12px] whitespace-nowrap text-accent no-underline hover:underline">
          <Plus size={12} aria-hidden="true" className="shrink-0" /> {s.action.label}
        </Link>
      </div>
    );
  }
  if (!s.path) {
    return (
      <div className={`${box} text-faint`}>
        {head}
        <span className="text-[12px]">noch nicht</span>
      </div>
    );
  }
  return (
    <Link to={s.path} className={`${box} text-text no-underline hover:bg-card-hover`}>
      {head}
      <span className={`text-[12px] whitespace-nowrap ${TEXT[s.tone]}`}>{s.state}</span>
    </Link>
  );
}

/** Inhalt des Tabs „Belegfluss“ (seit 0.75): alle zusammengehörigen Belege und was noch fehlt. */
export function FlowTab({ kind, id }: { kind: string; id: string }) {
  const q = useDocumentFlow(kind, id);
  if (q.isError) return <p className="m-0 text-warn-text">Belegfluss nicht verfügbar: {q.error.message}</p>;
  if (!q.data) return <p className="m-0 text-muted">Lädt …</p>;
  const { groups = [], hints = [] } = q.data;
  return (
    <div className="flex flex-col gap-4">
      {hints.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1.5 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          {hints.map((h) => (
            <li key={h.text + h.path} className="flex items-start gap-2">
              <TriangleAlert size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
              <span>
                {h.text}: <Link to={h.path}>{h.number ?? "Entwurf"}</Link>
              </span>
            </li>
          ))}
        </ul>
      )}
      {groups.map((g) => (
        <Card key={g.key} className="flex flex-col gap-2">
          <CardTitle title={g.label} />
          <ul className="m-0 flex list-none flex-col p-0">
            {g.docs.map((d) => (
              <FlowRow key={d.kind + d.id} doc={d} own={d.kind === kind && d.id === id} />
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}

function FlowRow({ doc: d, own }: { doc: FlowDoc; own: boolean }) {
  const name = (
    <>
      {d.label}
      {d.number && <span className="ml-1.5 font-mono text-[12.5px]">{d.number}</span>}
    </>
  );
  return (
    <li
      aria-current={own ? "true" : undefined}
      className={`flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-2 py-2.5 first:border-0 ${own ? "bg-accent-bg" : ""}`}
    >
      <div className="min-w-[200px] flex-1">
        {own ? <span className="font-semibold">{name}</span> : <Link to={d.path}>{name}</Link>}
        {own && <span className="ml-2 text-[12px] text-muted">dieser Beleg</span>}
        {(d.subtitle || d.hint) && (
          <div className="text-[12.5px] text-muted">
            {d.subtitle}
            {d.subtitle && d.hint && " · "}
            {d.hint && <span className="text-warn-text">{d.hint}</span>}
          </div>
        )}
      </div>
      <span className="w-[80px] text-[13px] text-muted tabular-nums">{d.day && formatDate(d.day)}</span>
      <span className="min-w-[90px] text-right text-[13px] tabular-nums md:w-[130px]">
        {d.amount !== null && formatMoney(d.amount)}
        {d.net && d.amount !== null && <span className="text-muted"> netto</span>}
      </span>
      <span className="ml-auto text-right md:w-[150px]">{d.status && <Badge tone={d.tone}>{d.status}</Badge>}</span>
    </li>
  );
}
