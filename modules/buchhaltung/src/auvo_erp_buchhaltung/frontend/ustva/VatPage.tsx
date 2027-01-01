import { ArrowLeft, ChevronDown, ChevronRight, Download, Info, Pencil, Plus, Trash2 } from "lucide-react";
import { Fragment, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Input,
  Link,
  saveBlob,
  Select,
  useCan,
  useDialog,
  useSearchParams,
} from "@auvo/core";

import {
  type Detail,
  filingPdfUrl,
  filled,
  type Line,
  type Overview,
  type Period,
  STATE,
  today,
  useDeleteEntry,
  useDetail,
  useFile,
  useItems,
  useOverview,
} from "./api";
import { ConfigForm } from "./ConfigForm";
import { EcCard, EcView } from "./EcView";
import { EntryForm } from "./EntryForm";
import { Checks, Value } from "./parts";

const METHOD = { ist: "Ist-Versteuerung", soll: "Soll-Versteuerung" };
const INTERVAL = { month: "monatlich", quarter: "vierteljährlich", none: "vom Finanzamt befreit" };

/** Umsatzsteuer-Voranmeldung: Zeiträume eines Jahres, Werte für ELSTER, Abgabe (seit 0.94). */
export function VatPage() {
  const [params, setParams] = useSearchParams();
  const now = new Date().getFullYear();
  const year = Number(params.get("jahr")) || now;
  const period = Number(params.get("zeitraum")) || null;
  const report = Number(params.get("zm")) || null;
  const { data, error, isLoading } = useOverview(year);
  const years = [...new Set([now + 1, now, now - 1, now - 2, year])].sort((a, b) => b - a);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Umsatzsteuer-Voranmeldung</h1>
          <p className="mt-1 mb-0 text-muted">Werte für Mein ELSTER. AuVo sendet nichts an das Finanzamt.</p>
        </div>
        <Field label="Jahr">
          {(id) => (
            <Select id={id} value={year} onChange={(e) => setParams({ jahr: e.target.value }, { replace: true })}>
              {years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <ErrorBox message={error?.message} />
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {report && <EcView key={`${year}-${report}`} year={year} period={report} onBack={() => setParams({ jahr: String(year) })} />}
      {data &&
        !report &&
        (period && data.config ? (
          <PeriodView key={`${year}-${period}`} year={year} period={period} onBack={() => setParams({ jahr: String(year) })} />
        ) : (
          <>
            <YearView key={year} data={data} onOpen={(p) => setParams({ jahr: String(year), zeitraum: String(p.number) })} />
            <EcCard year={year} onOpen={(n) => setParams({ jahr: String(year), zm: String(n) })} />
          </>
        ))}
    </div>
  );
}

// ---------- Jahr ----------

function YearView({ data, onOpen }: { data: Overview; onOpen: (p: Period) => void }) {
  const canManage = useCan("buchhaltung.ustva.manage");
  const [edit, setEdit] = useState(false);
  const c = data.config;
  return (
    <>
      {data.small_business && (
        <div className="flex gap-2.5 border border-info-line bg-info-bg p-3 text-[13px]">
          <Info size={16} className="mt-0.5 shrink-0 text-blue" aria-hidden="true" />
          <div>
            <div className="font-semibold">{data.year} bist du Kleinunternehmer und gibst normalerweise keine Voranmeldung ab.</div>
            <p className="mt-1 mb-0 text-muted">
              Ausnahme: Rechnungen aus dem Ausland ohne Umsatzsteuer („Reverse Charge“). Dafür schuldest du die Steuer selbst und meldest das betroffene
              Quartal. AuVo rechnet sie aus, wenn am Beleg unter „Positionen“ steht, worum es geht.
            </p>
          </div>
        </div>
      )}
      {!data.small_business && (
        <Card>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <CardTitle
              title={c ? "Festlegungen" : `Umsatzsteuer ${data.year} einrichten`}
              sub={
                c
                  ? [METHOD[c.method], INTERVAL[c.interval], c.extension && "Dauerfristverlängerung", c.special_prepayment && `Sondervorauszahlung ${formatMoney(c.special_prepayment)}`]
                      .filter(Boolean)
                      .join(" · ")
                  : "Ohne diese Angaben kann AuVo nicht rechnen"
              }
            />
            {c && canManage && !edit && (
              <Button onClick={() => setEdit(true)}>
                <Pencil size={15} aria-hidden="true" /> Ändern
              </Button>
            )}
          </div>
          {!c && !canManage && <p className="mt-3 mb-0 text-muted">Das Recht „Voranmeldung bearbeiten“ fehlt dir dafür.</p>}
          {canManage && (!c || edit) && <ConfigForm data={data} onDone={c ? () => setEdit(false) : undefined} />}
        </Card>
      )}
      {c?.interval === "none" && !data.small_business && (
        <p className="m-0 text-muted">Keine Voranmeldungen nötig. Die Umsatzsteuer gehört nur in die Jahreserklärung.</p>
      )}
      {data.periods.length > 0 && (
        <Card>
          <ul className="m-0 flex list-none flex-col p-0">
            {data.periods.map((p) => (
              <li key={p.number} className="border-t border-line-soft first:border-t-0">
                <button
                  type="button"
                  className="flex w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 border-0 bg-transparent px-0 py-3 text-left text-text hover:bg-card-hover"
                  onClick={() => onOpen(p)}
                >
                  <span className="min-w-36 font-semibold">{p.label}</span>
                  <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
                  {p.preliminary && <Badge tone="warn">Prüfung offen</Badge>}
                  <span className="text-[12.5px] text-muted">
                    {p.filed_on ? `abgegeben am ${formatDate(p.filed_on)}` : p.state === "none" ? "" : `Frist ${formatDate(p.due)}`}
                  </span>
                  <span className="ml-auto whitespace-nowrap">{formatMoney(p.payment)}</span>
                </button>
              </li>
            ))}
          </ul>
          <p className="m-0 border-t border-line-soft pt-3 text-[12px] text-faint">Beträge mit Minus bekommst du vom Finanzamt zurück.</p>
        </Card>
      )}
    </>
  );
}

// ---------- Zeitraum ----------

function PeriodView({ year, period, onBack }: { year: number; period: number; onBack: () => void }) {
  const { data, error, isLoading } = useDetail(year, period);
  const canManage = useCan("buchhaltung.ustva.manage");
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
              <h2 className="m-0 text-lg font-semibold">{data.period.label}</h2>
              <Badge tone={STATE[data.period.state].tone}>{STATE[data.period.state].label}</Badge>
              {data.period.preliminary && <Badge tone="warn">vorläufig</Badge>}
              <span className="text-muted">{data.period.state !== "none" && `Frist ${formatDate(data.period.due)}`}</span>
              <span className="ml-auto text-lg font-semibold whitespace-nowrap">{formatMoney(data.period.payment)}</span>
            </div>
            <p className="mt-1 mb-0 text-[13px] text-muted">
              {data.period.state === "none"
                ? "Als Kleinunternehmer ist hier nichts abzugeben."
                : Number(data.period.payment) === 0
                ? "Nichts zu zahlen. Abzugeben ist die Voranmeldung trotzdem."
                : Number(data.period.payment) < 0
                  ? "Überschuss: Das Finanzamt erstattet den Betrag."
                  : "Bis zur Frist an das Finanzamt zahlen, falls es nicht abbucht. Die Zahlung in der Bank auf Konto 1780 buchen."}
            </p>
          </Card>
          <Checks checks={data.checks} />
          <Lines year={year} data={data} />
          <Entries year={year} data={data} canManage={canManage} />
          <Filings year={year} data={data} canManage={canManage} />
        </>
      )}
    </>
  );
}

function Lines({ year, data }: { year: number; data: Detail }) {
  const [open, setOpen] = useState<number | null>(null);
  const shown = data.lines.filter(filled);
  let section = "";
  return (
    <Card>
      <div className="pb-3">
        <CardTitle title="Werte für ELSTER" sub="In Mein ELSTER „Umsatzsteuer-Voranmeldung“ öffnen und die Kennzahlen eintragen. Graue Zeilen rechnet ELSTER selbst" />
      </div>
      <ul className="m-0 list-none p-0 text-[13px]">
        {shown.map((l) => {
          const heading = l.section !== section;
          section = l.section;
          const expanded = open === l.number;
          return (
            <Fragment key={l.number}>
              {heading && (
                <li className="border-t border-line pt-4 pb-1.5 text-[12px] font-semibold text-muted">
                  {l.section}. {data.sections[l.section]}
                </li>
              )}
              <li className={`border-t border-line-soft px-2 py-2 -mx-2 ${l.total ? "bg-head" : ""}`}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="w-6 font-mono text-[12.5px] text-muted" title={`Zeile ${l.number}`}>
                    {l.number}
                  </span>
                  <span className="min-w-52 flex-1">
                    {l.total ? (
                      <span className="font-semibold">{l.label}</span>
                    ) : (
                      <button
                        type="button"
                        className="inline-flex cursor-pointer items-start gap-1.5 border-0 bg-transparent p-0 text-left text-text"
                        aria-expanded={expanded}
                        onClick={() => setOpen(expanded ? null : l.number)}
                      >
                        {expanded ? (
                          <ChevronDown size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                        ) : (
                          <ChevronRight size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                        )}
                        {l.label}
                      </button>
                    )}
                  </span>
                  <span className="ml-auto flex flex-wrap justify-end gap-x-4">
                    {l.base !== null && <Value kz={l.base_kz} value={l.base} copy />}
                    {l.tax !== null && (
                      <span className={l.computed ? "text-muted" : ""}>
                        <Value kz={l.tax_kz} value={l.tax} copy={!l.computed} />
                      </span>
                    )}
                  </span>
                </div>
                {expanded && <Items year={year} period={data.period.number} line={l} hasEntry={data.entries.some((e) => e.line === l.number)} />}
              </li>
            </Fragment>
          );
        })}
      </ul>
      <p className="m-0 border-t border-line-soft pt-3 text-[12px] text-faint">Vordruck: {data.form_source}</p>
    </Card>
  );
}

function Items({ year, period, line, hasEntry }: { year: number; period: number; line: Line; hasEntry: boolean }) {
  const { data, error, isLoading } = useItems(year, period, line.number);
  if (isLoading) return <p className="mt-2 mb-0 text-muted">Lädt …</p>;
  if (error) return <ErrorBox message={error.message} />;
  return (
    <ul className="mt-2 mb-1 flex list-none flex-col p-0 text-[12.5px] md:pl-9">
      {data?.map((i, n) => (
        <li key={n} className="flex flex-wrap items-baseline gap-x-3 border-t border-line-soft py-1.5">
          <span className="whitespace-nowrap">{formatDate(i.day)}</span>
          <span>{i.link ? <Link to={i.link}>{i.ref}</Link> : i.ref}</span>
          <span className="min-w-40 flex-1 break-words text-muted">{i.text ?? i.source_label}</span>
          <span className="ml-auto whitespace-nowrap">
            {line.base_kz ? `${formatMoney(i.net)} netto` : `${formatMoney(i.vat)} Steuer`}
          </span>
        </li>
      ))}
      {!data?.length && (
        <li className="text-muted">{line.tax_kz === "39" ? "Aus den Festlegungen des Jahres." : "Keine Belege."}</li>
      )}
      {hasEntry && <li className="border-t border-line-soft py-1.5 text-muted">Dazu kommen die Einträge von Hand unten.</li>}
    </ul>
  );
}

function Entries({ year, data, canManage }: { year: number; data: Detail; canManage: boolean }) {
  const [form, setForm] = useState(false);
  const remove = useDeleteEntry();
  const dialog = useDialog();
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Einträge von Hand" sub="Was nicht aus Belegen kommt: z. B. private Entnahmen" />
        {canManage && !form && (
          <Button onClick={() => setForm(true)}>
            <Plus size={15} aria-hidden="true" /> Eintrag
          </Button>
        )}
      </div>
      {form && <EntryForm year={year} data={data} onDone={() => setForm(false)} />}
      <ErrorBox message={remove.error?.message} />
      {data.entries.length === 0 && !form && <p className="mt-3 mb-0 text-muted">Keine Einträge.</p>}
      {data.entries.length > 0 && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.entries.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-t-0">
              <span className="font-mono text-[12.5px] text-muted">Zeile {e.line}</span>
              <span className="min-w-40 flex-1 break-words">{e.note}</span>
              {e.base !== null && <span className="whitespace-nowrap">{formatMoney(e.base)}</span>}
              {e.tax !== null && <span className="whitespace-nowrap text-muted">Steuer {formatMoney(e.tax)}</span>}
              {canManage && (
                <IconButton
                  label={`Eintrag „${e.note}“ löschen`}
                  onClick={async () => {
                    const ok = await dialog.confirm({
                      title: "Eintrag löschen?",
                      message: `„${e.note}“ zählt dann nicht mehr für ${data.period.label}.`,
                      confirmLabel: "Löschen",
                      danger: true,
                    });
                    if (ok) remove.mutate(e.id);
                  }}
                >
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Filings({ year, data, canManage }: { year: number; data: Detail; canManage: boolean }) {
  const file = useFile();
  const [form, setForm] = useState(false);
  const [filedOn, setFiledOn] = useState(today);
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { state, preliminary, number } = data.period;
  const again = data.filings.length > 0;
  const fields = file.error instanceof ApiError ? file.error.fields : {};
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Abgabe" sub="Nach dem Absenden in Mein ELSTER hier festhalten. Spätere Änderungen fallen dann auf" />
        {canManage && !form && state !== "running" && state !== "filed" && (
          <Button variant="primary" onClick={() => setForm(true)}>
            {again ? "Berichtigte Abgabe festhalten" : "Als abgegeben festhalten"}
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
          In Mein ELSTER eine berichtigte Voranmeldung senden: „Berichtigte Anmeldung“ (Kennzahl 10) ankreuzen und alle Werte neu eintragen.
        </div>
      )}
      {form && (
        <form
          className="mt-3 flex flex-col gap-3 border border-line p-3"
          onSubmit={(e) => {
            e.preventDefault();
            file.mutate(
              { year, period: number, filed_on: filedOn, note: note.trim() || null, confirm_preliminary: confirm },
              { onSuccess: () => setForm(false) },
            );
          }}
        >
          <div className="grid items-start gap-3 md:grid-cols-[180px_1fr]">
            <Field label="Abgegeben am" error={fields.filed_on}>
              {(id) => <Input id={id} type="date" value={filedOn} max={today()} onChange={(e) => setFiledOn(e.target.value)} />}
            </Field>
            <Field label="Notiz" hint="z. B. Transferticket aus ELSTER">
              {(id) => <Input id={id} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}
            </Field>
          </div>
          {preliminary && <Checkbox label="Trotz offener Prüfungen festhalten" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />}
          {file.error && Object.keys(fields).length === 0 && <ErrorBox message={file.error.message} />}
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={file.isPending || !filedOn || (preliminary && !confirm)}>
              Festhalten
            </Button>
            <Button variant="ghost" onClick={() => setForm(false)}>
              Abbrechen
            </Button>
          </div>
        </form>
      )}
      <ErrorBox message={error} />
      {!again && !form && <p className="mt-3 mb-0 text-muted">{state === "running" ? "Der Zeitraum läuft noch." : "Noch nicht festgehalten."}</p>}
      {again && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.filings.map((f) => (
            <li key={f.id} className="flex items-center gap-3 border-t border-line-soft py-2 first:border-t-0">
              <div className="min-w-0 flex-1">
                {formatDate(f.filed_on)} · {formatMoney(f.payment)}
                {f.corrected && <span className="ml-2 text-[12px] text-muted">berichtigt</span>}
                {f.preliminary && <span className="ml-2 text-[12px] text-warn-text">mit offenen Prüfungen</span>}
                {f.note && <div className="text-[12px] break-words text-muted">{f.note}</div>}
              </div>
              <IconButton
                label={`PDF der Abgabe vom ${formatDate(f.filed_on)}`}
                onClick={() => {
                  setError(null);
                  http
                    .blob(filingPdfUrl(f.id))
                    .then((b) => saveBlob(b, `UStVA-${year}-${String(number).padStart(2, "0")}${f.corrected ? "-berichtigt" : ""}.pdf`))
                    .catch((e: Error) => setError(e.message));
                }}
              >
                <Download size={15} aria-hidden="true" />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
