import { AlertTriangle, Check, Copy } from "lucide-react";
import { useState } from "react";

import { Card, CardTitle, ErrorBox, Field, IconButton, Link, Select, useSearchParams } from "@auvo/core";

import { useYears } from "../eur/api";
import { type HelpLine, useHelp } from "./api";

type Done = Record<string, string>;

/** Abgehakte Zeilen mit dem übertragenen Wert, nur in diesem Browser. Ändert sich der Wert, fällt der Haken weg. */
function useDone(year: number) {
  const key = `auvo.ausfuellhilfe.${year}`;
  const read = (): Done => {
    try {
      return JSON.parse(localStorage.getItem(key) ?? "{}") as Done;
    } catch {
      return {};
    }
  };
  const [state, setState] = useState<{ key: string; done: Done }>(() => ({ key, done: read() }));
  const done = state.key === key ? state.done : read();
  return {
    done,
    set(id: string, value: string | null) {
      const next = { ...done };
      if (value === null) delete next[id];
      else next[id] = value;
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // ohne Speicher gilt der Haken nur bis zum Neuladen
      }
      setState({ key, done: next });
    },
  };
}

function Value({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="inline-flex items-center gap-1">
      <span className="font-mono text-[13px]">{value}</span>
      <IconButton
        label={`${label} kopieren`}
        onClick={() => {
          void navigator.clipboard?.writeText(value).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          });
        }}
      >
        {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
      </IconButton>
    </span>
  );
}

function Row({ line, was, onCheck }: { line: HelpLine; was: string | undefined; onCheck: (value: string | null) => void }) {
  const current = `${line.value ?? ""}|${line.nabz ?? ""}`;
  const checked = was === current;
  const name = line.number ? `Zeile ${line.number}` : line.label;
  return (
    <tr className={`border-t border-line-soft ${line.computed ? "bg-head text-muted" : ""}`}>
      <td className="w-10 px-4 py-2">
        {!line.computed && (
          <input type="checkbox" aria-label={`${name} übertragen`} checked={checked} onChange={(e) => onCheck(e.target.checked ? current : null)} />
        )}
      </td>
      <td className="w-14 px-2 py-2 font-mono text-[12.5px] text-muted">{line.number ?? "–"}</td>
      <td className="px-2 py-2">
        <span className={checked ? "text-muted" : ""}>{line.label}</span>
        {line.computed && <div className="text-[12px]">Rechnet ELSTER, nur vergleichen</div>}
        {line.hint && <div className="text-[12px] text-muted">{line.hint}</div>}
        {was !== undefined && !checked && <div className="text-[12px] text-warn-text">Wert hat sich seit dem Abhaken geändert</div>}
      </td>
      <td className="px-4 py-2 text-right whitespace-nowrap">
        {line.value !== null && <Value value={line.value} label={name} />}
        {line.nabz !== null && (
          <div className="text-[12px] text-muted">
            nicht abziehbar <Value value={line.nabz} label={`${name} nicht abziehbar`} />
          </div>
        )}
      </td>
    </tr>
  );
}

/** Ausfüllhilfe für Mein ELSTER: Zeilen in der Reihenfolge des Vordrucks zum Abschreiben (seit 0.64). */
export function HelpPage() {
  const [params, setParams] = useSearchParams();
  const years = useYears().data;
  const year = Number(params.get("jahr")) || years?.current || new Date().getFullYear();
  const { data, error, isLoading } = useHelp(year);
  const { done, set } = useDone(year);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Ausfüllhilfe ELSTER</h1>
          <p className="mt-1 mb-0 text-muted">Werte für die Anlage EÜR in Mein ELSTER. AuVo sendet nichts an das Finanzamt.</p>
        </div>
        <Field label="Steuerjahr">
          {(id) => (
            <Select id={id} value={year} onChange={(e) => setParams({ jahr: e.target.value }, { replace: true })}>
              {[...new Set([...(years?.years ?? []), year])].map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      {error && <ErrorBox message={error.message} />}
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {data && (
        <>
          {data.open_checks.length > 0 && (
            <div className="flex gap-2.5 border border-warn/40 bg-warn-bg p-3 text-[13px] text-warn-text">
              <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              <div>
                <div className="font-semibold">
                  {data.preliminary ? "Noch nicht übertragen: Die Zahlen sind vorläufig" : "Vor dem Übertragen ansehen"}
                </div>
                <ul className="mt-1 mb-1 pl-4">
                  {data.open_checks.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
                <Link to={`/buchhaltung?jahr=${year}`}>Zu den Prüfungen der EÜR</Link>
              </div>
            </div>
          )}
          <Card>
            <CardTitle title="So gehst du vor" />
            <ol className="mt-3 mb-0 flex flex-col gap-1 pl-5 text-[13px]">
              <li>In Mein ELSTER das Formular „Einnahmenüberschussrechnung (Anlage EÜR)“ für {year} öffnen.</li>
              <li>Die Zeilen unten eintragen und abhaken. Zeilen, die hier fehlen, bleiben leer (auch keine 0,00).</li>
              <li>In ELSTER prüfen lassen und die Summen mit den grauen Zeilen vergleichen.</li>
              <li>Den Gewinn auch in deiner Einkommensteuererklärung eintragen (Gewerbebetrieb: Anlage G).</li>
              <li>Nach dem Absenden das Jahr auf der Seite EÜR abschließen, damit spätere Änderungen auffallen.</li>
            </ol>
          </Card>
          {data.sections.map((s) => (
            <Card key={`${s.form}-${s.title}`} className="overflow-x-auto p-0">
              <div className="px-5 pt-4 pb-3">
                <CardTitle title={s.title} sub={`Anlage ${s.form} ${data.form_year}`} />
              </div>
              <table className="w-full min-w-[560px] border-collapse text-[13px]">
                <tbody>
                  {s.lines.map((l) => {
                    const id = `${s.form}-${l.number ?? l.label}`;
                    return <Row key={id} line={l} was={done[id]} onCheck={(v) => set(id, v)} />;
                  })}
                </tbody>
              </table>
            </Card>
          ))}
          <p className="m-0 text-[12px] text-faint">Formular: {data.form_source}. Die Haken merkt sich nur dieser Browser.</p>
        </>
      )}
    </div>
  );
}
