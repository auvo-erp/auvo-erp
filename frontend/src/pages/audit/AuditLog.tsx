import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { type AuditCategory, CATEGORY_LABEL, useAudit } from "../../api/audit";
import { Button, Field, Input, Select } from "../../components/form";
import { Card } from "../../components/ui";
import { AuditEntries } from "./AuditEntries";

const PAGE = 50;

export function AuditLog() {
  const [params, setParams] = useSearchParams();
  const category = (params.get("art") as AuditCategory | null) ?? undefined;
  const q = params.get("q") ?? "";
  const offset = Number(params.get("ab") ?? 0);
  const [search, setSearch] = useState(q);
  const log = useAudit({ category, q: q || undefined, limit: PAGE, offset });

  const update = (next: Record<string, string>) => {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    setParams(p, { replace: true });
  };

  // Suche verzögert übernehmen
  useEffect(() => {
    const t = setTimeout(() => {
      if (search !== q) update({ q: search, ab: "" });
    }, 300);
    return () => clearTimeout(t);
  });

  const total = log.data?.total ?? 0;
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Protokoll</h1>
        <p className="mt-1 mb-0 text-muted">
          Anmeldungen und Änderungen in diesem Mandanten. Einträge sind unveränderbar; Anmeldungen werden nach 12
          Monaten gelöscht, Änderungen nach 10 Jahren.
        </p>
      </div>

      <Card className="flex flex-wrap items-start gap-3">
        <div className="w-[220px]">
          <Field label="Bereich">
            {(id) => (
              <Select id={id} value={category ?? ""} onChange={(e) => update({ art: e.target.value, ab: "" })}>
                <option value="">Alle</option>
                {(Object.keys(CATEGORY_LABEL) as AuditCategory[]).map((c) => (
                  <option key={c} value={c}>
                    {CATEGORY_LABEL[c]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <div className="min-w-[240px] flex-1">
          <Field label="Suche" hint="In Beschreibung, Aktion und Benutzer">
            {(id) => <Input id={id} type="search" value={search} onChange={(e) => setSearch(e.target.value)} />}
          </Field>
        </div>
      </Card>

      <Card>
        {log.isLoading && <p className="m-0 text-muted">Lädt …</p>}
        {log.isError && <p className="m-0 text-warn-text">{log.error.message}</p>}
        {log.data && <AuditEntries items={log.data.items} />}
        {total > PAGE && (
          <div className="mt-3 flex items-center justify-between gap-2">
            <span className="text-[12.5px] text-muted">
              {offset + 1}–{Math.min(offset + PAGE, total)} von {total}
            </span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => update({ ab: String(Math.max(0, offset - PAGE)) })}>
                <ChevronLeft size={15} aria-hidden="true" /> Neuere
              </Button>
              <Button variant="ghost" disabled={offset + PAGE >= total} onClick={() => update({ ab: String(offset + PAGE) })}>
                Ältere <ChevronRight size={15} aria-hidden="true" />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
