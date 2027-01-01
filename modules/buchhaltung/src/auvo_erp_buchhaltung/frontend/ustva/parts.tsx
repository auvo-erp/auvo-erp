import { AlertTriangle, Check as Tick, Copy, Info } from "lucide-react";
import { useState } from "react";

import { Card, CardTitle, IconButton } from "@auvo/core";

import { type Check, plain } from "./api";

export function Checks({ checks }: { checks: Check[] }) {
  if (!checks.length) return null;
  return (
    <Card>
      <CardTitle title="Vor der Abgabe ansehen" />
      <ul className="mt-3 mb-0 flex list-none flex-col gap-3 p-0">
        {checks.map((c) => (
          <li key={c.id} className="flex gap-2.5">
            {c.level === "error" ? (
              <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warn-text" role="img" aria-label="Fehler" />
            ) : (
              <Info size={16} className="mt-0.5 shrink-0 text-blue" role="img" aria-label="Hinweis" />
            )}
            <div className="min-w-0">
              <div className="font-semibold">{c.title}</div>
              <ul className="mt-1 mb-0 pl-4 text-[13px] break-words text-muted">
                {c.items.map((i) => (
                  <li key={i}>{i}</li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function Value({ kz, value, copy, name }: { kz: string | null; value: string; copy: boolean; name?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      {kz && (
        <span className="border border-line px-1 font-mono text-[11px] text-muted" title={`Kennzahl ${kz}`}>
          {kz}
        </span>
      )}
      <span className="font-mono text-[13px]">{plain(value)}</span>
      {copy && (
        <IconButton
          label={`${name ?? `Kennzahl ${kz}`} kopieren`}
          onClick={() => {
            void navigator.clipboard?.writeText(plain(value)).then(() => {
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            });
          }}
        >
          {copied ? <Tick size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
        </IconButton>
      )}
    </span>
  );
}
