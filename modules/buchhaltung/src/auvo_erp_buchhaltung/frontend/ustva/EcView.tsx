import { ArrowLeft, ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";

import { ApiError, Badge, Button, Card, CardTitle, ErrorBox, Field, formatDate, formatMoney, Input, Link, useCan } from "@auvo/core";

import { type EcDetail, type EcRow, STATE, today, useEcDetail, useEcYear, useFileEc } from "./api";
import { Checks, Value } from "./parts";

const KIND = { L: "Lieferung von Waren", S: "sonstige Leistung" };

/** Zusammenfassende Meldungen des Jahres; nur, wenn es Umsätze mit Unternehmen in der EU gibt. */
export function EcCard({ year, onOpen }: { year: number; onOpen: (period: number) => void }) {
  const { data, error } = useEcYear(year);
  if (error) return <ErrorBox message={error.message} />;
  if (!data?.length) return null;
  return (
    <Card>
      <CardTitle
        title="Zusammenfassende Meldung"
        sub="Umsätze mit Unternehmen in der EU je USt-IdNr., abzugeben beim Bundeszentralamt für Steuern"
      />
      <ul className="mt-2 mb-0 flex list-none flex-col p-0">
        {data.map((p) => (
          <li key={p.number} className="border-t border-line-soft first:border-t-0">
            <button
              type="button"
              className="flex w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 border-0 bg-transparent px-0 py-3 text-left text-text hover:bg-card-hover"
              onClick={() => onOpen(p.number)}
            >
              <span className="min-w-36 font-semibold">{p.label}</span>
              <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
              <span className="text-[12.5px] text-muted">
                {p.filed_on ? `abgegeben am ${formatDate(p.filed_on)}` : p.state === "none" ? "" : `Frist ${formatDate(p.due)}`}
              </span>
              <span className="ml-auto whitespace-nowrap">{formatMoney(p.total)}</span>
            </button>
          </li>
        ))}
      </ul>
      {data.some((p) => p.number <= 12) && (
        <p className="m-0 border-t border-line-soft pt-3 text-[12px] text-faint">
          Monatlich, weil die Lieferungen in einem Vierteljahr über 50.000 € lagen. Leistungen stehen im letzten Monat des Vierteljahrs.
        </p>
      )}
    </Card>
  );
}

export function EcView({ year, period, onBack }: { year: number; period: number; onBack: () => void }) {
  const { data, error, isLoading } = useEcDetail(year, period);
  return (
    <>
      <div>
        <Button variant="ghost" onClick={onBack}>
          <ArrowLeft size={15} aria-hidden="true" /> Alle Zeiträume {year}
        </Button>
      </div>
      <ErrorBox message={error?.message} />
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {data && (
        <>
          <Card>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <h2 className="m-0 text-lg font-semibold">Zusammenfassende Meldung {data.period.label}</h2>
              <Badge tone={STATE[data.period.state].tone}>{STATE[data.period.state].label}</Badge>
              {data.period.state !== "none" && <span className="text-muted">Frist {formatDate(data.period.due)}</span>}
            </div>
          </Card>
          <Checks checks={data.checks} />
          <Rows data={data} />
          <Filing year={year} data={data} />
        </>
      )}
    </>
  );
}

function Rows({ data }: { data: EcDetail }) {
  return (
    <Card>
      <CardTitle
        title="Werte für die Meldung"
        sub="Im BZStOnline-Portal oder in Mein ELSTER „Zusammenfassende Meldung“ öffnen und je Zeile eintragen. Beträge in vollen Euro"
      />
      {data.rows.length === 0 && <p className="mt-3 mb-0 text-muted">In diesem Zeitraum ist nichts zu melden.</p>}
      <ul className="mt-3 mb-0 list-none p-0 text-[13px]">
        {data.rows.map((r) => (
          <Row key={`${r.vat_id}${r.kind}`} row={r} />
        ))}
      </ul>
    </Card>
  );
}

function Row({ row }: { row: EcRow }) {
  const [open, setOpen] = useState(false);
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <li className="border-t border-line-soft py-2 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <button
          type="button"
          className="inline-flex min-w-40 flex-1 cursor-pointer items-start gap-1.5 border-0 bg-transparent p-0 text-left text-text"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Icon size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
          {row.party_name || "Kunde"}
        </button>
        {row.vat_id ? <Value kz={null} value={row.vat_id} copy name={`USt-IdNr. ${row.vat_id}`} /> : <Badge tone="warn">USt-IdNr. fehlt</Badge>}
        <span className="whitespace-nowrap">
          <span className="border border-line px-1 font-mono text-[11px] text-muted">{row.kind}</span> {KIND[row.kind]}
        </span>
        <span className="ml-auto">
          <Value kz={null} value={String(row.amount)} copy name={`Betrag ${row.amount}`} />
        </span>
      </div>
      {open && (
        <ul className="mt-2 mb-1 flex list-none flex-col p-0 text-[12.5px] md:pl-6">
          {row.items.map((i, n) => (
            <li key={n} className="flex flex-wrap items-baseline gap-x-3 border-t border-line-soft py-1.5">
              <span className="whitespace-nowrap">{formatDate(i.day)}</span>
              <Link to={`/rechnungen/${i.invoice_id}`}>{i.ref}</Link>
              <span className="ml-auto whitespace-nowrap">{formatMoney(i.net)}</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Filing({ year, data }: { year: number; data: EcDetail }) {
  const canManage = useCan("buchhaltung.ustva.manage");
  const file = useFileEc();
  const [form, setForm] = useState(false);
  const [filedOn, setFiledOn] = useState(today);
  const [note, setNote] = useState("");
  const { state, number } = data.period;
  const again = data.filings.length > 0;
  const fields = file.error instanceof ApiError ? file.error.fields : {};
  if (state === "none") return null;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Abgabe" sub="Nach dem Absenden hier festhalten. Spätere Änderungen fallen dann auf" />
        {canManage && !form && state !== "running" && state !== "filed" && (
          <Button variant="primary" onClick={() => setForm(true)}>
            {again ? "Berichtigte Meldung festhalten" : "Als abgegeben festhalten"}
          </Button>
        )}
      </div>
      {data.deviations.length > 0 && (
        <div className="mt-3 border border-warn/40 bg-warn-bg p-3 text-[13px] text-warn-text">
          <div className="font-semibold">Seit der Abgabe hat sich etwas geändert</div>
          <ul className="mt-1 mb-1 pl-4">
            {data.deviations.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
          Innerhalb eines Monats eine berichtigte Meldung senden.
        </div>
      )}
      {form && (
        <form
          className="mt-3 flex flex-col gap-3 border border-line p-3"
          onSubmit={(e) => {
            e.preventDefault();
            file.mutate({ year, period: number, filed_on: filedOn, note: note.trim() || null }, { onSuccess: () => setForm(false) });
          }}
        >
          <div className="grid items-start gap-3 md:grid-cols-[180px_1fr]">
            <Field label="Abgegeben am" error={fields.filed_on}>
              {(id) => <Input id={id} type="date" value={filedOn} max={today()} onChange={(e) => setFiledOn(e.target.value)} />}
            </Field>
            <Field label="Notiz" hint="z. B. Nummer der Übertragung">
              {(id) => <Input id={id} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}
            </Field>
          </div>
          {file.error && Object.keys(fields).length === 0 && <ErrorBox message={file.error.message} />}
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={file.isPending || !filedOn}>
              Festhalten
            </Button>
            <Button variant="ghost" onClick={() => setForm(false)}>
              Abbrechen
            </Button>
          </div>
        </form>
      )}
      {!again && !form && <p className="mt-3 mb-0 text-muted">{state === "running" ? "Der Zeitraum läuft noch." : "Noch nicht festgehalten."}</p>}
      {again && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.filings.map((f) => (
            <li key={f.id} className="border-t border-line-soft py-2 first:border-t-0">
              {formatDate(f.filed_on)}
              {f.corrected && <span className="ml-2 text-[12px] text-muted">berichtigt</span>}
              {f.note && <div className="text-[12px] break-words text-muted">{f.note}</div>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
