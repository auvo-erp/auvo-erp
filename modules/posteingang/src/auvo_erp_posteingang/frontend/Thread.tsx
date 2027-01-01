import { ArrowDownLeft, ArrowUpRight } from "lucide-react";
import { useState } from "react";

import { Card, CardTitle, formatDate, Link } from "@auvo/core";

import { useThread } from "./api";
import { withoutQuote } from "./compose";

/** Alle Mails einer Unterhaltung, älteste zuerst; erscheint erst ab zwei Mails. */
export function Thread({ id }: { id: string }) {
  const { data } = useThread(id);
  const [open, setOpen] = useState<string | null>(null);
  if (!data || data.length < 2) return null;
  return (
    <Card>
      <CardTitle title="Unterhaltung" sub={`${data.length} Mails, die älteste zuerst`} />
      <ul className="mt-3 mb-0 flex list-none flex-col p-0">
        {data.map((m) => {
          const Icon = m.direction === "out" ? ArrowUpRight : ArrowDownLeft;
          return (
            <li key={m.id} className="border-t border-line-soft py-2.5 first:border-t-0" aria-current={m.current || undefined}>
              <button
                type="button"
                aria-expanded={open === m.id}
                onClick={() => setOpen(open === m.id ? null : m.id)}
                className="flex w-full items-start gap-2.5 text-left"
              >
                <Icon size={16} aria-hidden="true" className={`mt-0.5 shrink-0 ${m.direction === "out" ? "text-muted" : "text-blue"}`} />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap justify-between gap-x-3">
                    <span className={m.current ? "font-semibold" : ""}>
                      {m.direction === "out" ? `Du an ${m.who}` : m.who}
                      {m.current && <span className="font-normal text-muted"> (diese Mail)</span>}
                    </span>
                    <span className="text-[12px] text-muted">{m.at ? formatDate(m.at) : ""}</span>
                  </span>
                  {open !== m.id && <span className="block truncate text-[13px] text-muted">{withoutQuote(m.text)}</span>}
                </span>
              </button>
              {open === m.id && (
                <div className="mt-2 pl-[26px]">
                  <div className="max-h-[360px] overflow-auto text-[14px] break-words whitespace-pre-wrap">{withoutQuote(m.text)}</div>
                  {!m.current && (
                    <p className="mt-2 mb-0 text-[13px]">
                      {m.path ? <Link to={m.path}>Mail öffnen</Link> : <span className="text-muted">Aus dem ERP verschickt</span>}
                    </p>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
