import { Plus } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { FIELD_TYPE_LABEL, useFieldDefinitions, useFieldEntities } from "../../api/fields";
import { Button, Segmented } from "../../components/form";
import { DEFAULT_GROUP } from "../../components/CustomFields";
import { Card } from "../../components/ui";

export function FieldList() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const entity = params.get("objekt") ?? "party";
  const archived = params.get("archiv") === "1";
  const entities = useFieldEntities();
  const { data, isLoading, isError, error } = useFieldDefinitions(entity, archived);
  const entityLabel = entities.data?.find((e) => e.key === entity)?.label ?? entity;

  function update(next: Record<string, string | null>) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v === null) p.delete(k);
      else p.set(k, v);
    }
    setParams(p, { replace: true });
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Eigene Felder</h1>
          <p className="mt-1 mb-0 text-muted">
            Zusätzliche Angaben ohne Programmierung. Sie erscheinen im Formular und in der Akte.
          </p>
        </div>
        <Button variant="primary" onClick={() => navigate(`/system/felder/neu?objekt=${entity}`)}>
          <Plus size={16} aria-hidden="true" /> Neues Feld
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        {entities.data && (
          <Segmented
            label="Objekt"
            value={entity}
            onChange={(v) => update({ objekt: v })}
            options={entities.data.map((e) => ({ value: e.key, label: e.label }))}
          />
        )}
        <label className="ml-auto inline-flex items-center gap-2 text-muted">
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => update({ archiv: e.target.checked ? "1" : null })}
            className="size-4 accent-[var(--color-accent)]"
          />
          Archivierte anzeigen
        </label>
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className="w-full min-w-[760px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">BEZEICHNUNG</th>
              <th className="px-3 py-2.5 font-semibold">SCHLÜSSEL</th>
              <th className="px-3 py-2.5 font-semibold">TYP</th>
              <th className="px-3 py-2.5 font-semibold">GRUPPE</th>
              <th className="px-4 py-2.5 font-semibold">MERKMALE</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={5} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-muted">
                  Noch keine eigenen Felder für „{entityLabel}“.
                </td>
              </tr>
            )}
            {data?.map((d) => (
              <tr key={d.id} className={`border-t border-line-soft hover:bg-card-hover ${d.archived_at ? "opacity-70" : ""}`}>
                <td className="px-4 py-3">
                  <Link to={`/system/felder/${d.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {d.label}
                  </Link>
                  {d.help_text && <div className="text-[12px] text-faint">{d.help_text}</div>}
                </td>
                <td className="px-3 py-3 font-mono text-[12.5px] text-muted">{d.key}</td>
                <td className="px-3 py-3 text-soft">{FIELD_TYPE_LABEL[d.field_type]}</td>
                <td className="px-3 py-3 text-soft">{d.group_name ?? DEFAULT_GROUP}</td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap gap-1">
                    {d.required && <Pill>Pflicht</Pill>}
                    {d.searchable && <Pill>Durchsuchbar</Pill>}
                    {d.is_personal && <Pill tone="violet">Personenbezogen</Pill>}
                    {d.sensitivity === "sensitive" && <Pill tone="warn">Sensibel</Pill>}
                    {d.archived_at && <Pill>Archiviert</Pill>}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function Pill({ children, tone }: { children: string; tone?: "violet" | "warn" }) {
  const cls =
    tone === "violet"
      ? "border-violet text-violet-text bg-violet-bg"
      : tone === "warn"
        ? "border-warn bg-warn-bg text-warn-text"
        : "border-line text-muted";
  return <span className={`border px-2 py-0.5 text-[11px] font-semibold ${cls}`}>{children}</span>;
}
