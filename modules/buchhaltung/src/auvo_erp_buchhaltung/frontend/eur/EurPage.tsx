import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Download, Info, Lock, Pencil, Plus, Trash2 } from "lucide-react";
import { Fragment, type ReactNode, useState } from "react";

import {
  ApiError,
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
  type Check,
  type Code,
  closingPdfUrl,
  type Line,
  type ManualValue,
  type Period,
  type Report,
  reportFilename,
  reportUrl,
  useClose,
  useClosings,
  useCodes,
  useCreateManual,
  useDeleteManual,
  useFlows,
  useManualValues,
  useReport,
  useUpdateManual,
  useYears,
} from "./api";

const HAS_VALUE = (l: Line) => Number(l.abz) !== 0 || Number(l.nabz) !== 0;

function Badge({ tone, children }: { tone: "good" | "warn" | "muted"; children: ReactNode }) {
  const cls = {
    good: "border-good/40 bg-good-bg text-good-text",
    warn: "border-warn/40 bg-warn-bg text-warn-text",
    muted: "border-line text-muted",
  }[tone];
  return <span className={`inline-flex items-center gap-1.5 border px-2.5 py-0.5 text-[12px] ${cls}`}>{children}</span>;
}

function Status({ report }: { report: Report }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {report.preliminary ? (
        <Badge tone="warn">
          <AlertTriangle size={13} aria-hidden="true" /> Vorläufig
        </Badge>
      ) : (
        <Badge tone="good">
          <CheckCircle2 size={13} aria-hidden="true" /> Prüfungen ohne Fehler
        </Badge>
      )}
      {report.closing && (
        <Badge tone="muted">
          <Lock size={13} aria-hidden="true" /> Abgeschlossen am {formatDate(report.closing.closed_at)}
        </Badge>
      )}
      {report.deviations.length > 0 && (
        <Badge tone="warn">
          <AlertTriangle size={13} aria-hidden="true" /> Weicht vom Abschluss ab
        </Badge>
      )}
      {report.small_business && <Badge tone="muted">Kleinunternehmer</Badge>}
      {!report.full_year && <Badge tone="muted">Zwischenstand ohne AfA und Jahreswerte</Badge>}
    </div>
  );
}

function Checks({ checks }: { checks: Check[] }) {
  const open = checks.filter((c) => !c.ok);
  const passed = checks.length - open.length;
  return (
    <Card>
      <CardTitle title="Prüfungen" sub={`${passed} von ${checks.length} ohne Befund`} />
      {open.length > 0 && (
        <ul className="mt-3 mb-0 flex list-none flex-col gap-3 p-0">
          {open.map((c) => (
            <li key={c.id} className="flex gap-2.5">
              {c.level === "error" ? (
                <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warn-text" aria-label="Fehler" />
              ) : (
                <Info size={16} className="mt-0.5 shrink-0 text-blue" aria-label="Hinweis" />
              )}
              <div>
                <div className="font-semibold">
                  <span className="mr-1.5 font-mono text-[12px] text-faint">{c.id}</span>
                  {c.title}
                </div>
                {c.items.length > 0 && (
                  <ul className="mt-1 mb-0 pl-4 text-[13px] text-muted">
                    {c.items.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Flows({ period, line }: { period: Period; line: number }) {
  const { data, isLoading, error } = useFlows(period, line);
  if (isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (error) return <ErrorBox message={error.message} />;
  if (!data?.length) return <p className="m-0 text-muted">Keine Einzelposten.</p>;
  return (
    <table className="w-full border-collapse text-[12.5px]">
      <thead>
        <tr className="text-left text-[11px] tracking-[0.06em] text-faint">
          <th className="py-1 pr-3 font-semibold">DATUM</th>
          <th className="py-1 pr-3 font-semibold">BELEG</th>
          <th className="py-1 pr-3 font-semibold">TEXT</th>
          <th className="py-1 pr-3 font-semibold">KONTO</th>
          <th className="py-1 pr-3 font-semibold">QUELLE</th>
          <th className="py-1 text-right font-semibold">BETRAG</th>
        </tr>
      </thead>
      <tbody>
        {data.map((f, i) => (
          <tr key={i} className="border-t border-line-soft">
            <td className="py-1.5 pr-3 whitespace-nowrap">{f.date ? formatDate(f.date) : "Jahreswert"}</td>
            <td className="py-1.5 pr-3">{f.link ? <Link to={f.link}>{f.ref}</Link> : f.ref}</td>
            <td className="py-1.5 pr-3 text-muted">
              {f.text ?? ""}
              {f.note && <div className="text-[11.5px] text-warn-text">{f.note}</div>}
            </td>
            <td className="py-1.5 pr-3 font-mono">{f.account ?? "–"}</td>
            <td className="py-1.5 pr-3 text-muted">{f.source_label}</td>
            <td className="py-1.5 text-right whitespace-nowrap">{formatMoney(f.amount)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Lines({ report, period }: { report: Report; period: Period }) {
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const shown = report.lines.filter((l) => all || l.total || HAS_VALUE(l));
  let section = "";
  return (
    <Card className="overflow-x-auto p-0">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4 pb-3">
        <CardTitle title={`Anlage EÜR ${report.form_year}`} sub="Zeile anklicken für die Einzelposten" />
        <Checkbox label="Alle Zeilen" checked={all} onChange={(e) => setAll(e.target.checked)} />
      </div>
      <table className="w-full min-w-[640px] border-collapse text-[13px]">
        <thead>
          <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
            <th className="w-16 px-4 py-2.5 font-semibold">ZEILE</th>
            <th className="px-3 py-2.5 font-semibold">BEZEICHNUNG</th>
            <th className="w-36 px-3 py-2.5 text-right font-semibold">BETRAG</th>
            <th className="w-36 px-4 py-2.5 text-right font-semibold">NICHT ABZIEHBAR</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((l) => {
            const heading = l.section !== section;
            section = l.section;
            const clickable = !l.total && HAS_VALUE(l);
            const expanded = open === l.number;
            return (
              <Fragment key={l.number}>
                {heading && (
                  <tr className="border-t border-line">
                    <td colSpan={4} className="px-4 pt-4 pb-1.5 text-[12px] font-semibold tracking-[0.04em] text-muted">
                      {report.sections[l.section]}
                    </td>
                  </tr>
                )}
                <tr className={`border-t border-line-soft ${l.total ? "bg-head font-semibold" : ""} ${clickable ? "hover:bg-card-hover" : ""}`}>
                  <td className="px-4 py-2 font-mono text-[12.5px] text-muted">{l.number}</td>
                  <td className="px-3 py-2">
                    {clickable ? (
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
                    ) : (
                      <span className={l.total ? "" : "pl-[21px]"}>{l.label}</span>
                    )}
                    {l.manual && <span className="ml-2 border border-line px-2 py-0.5 text-[11px] text-muted">von Hand</span>}
                  </td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">{formatMoney(l.abz)}</td>
                  <td className="px-4 py-2 text-right whitespace-nowrap text-muted">{l.twocol ? formatMoney(l.nabz) : ""}</td>
                </tr>
                {expanded && (
                  <tr>
                    <td />
                    <td colSpan={3} className="px-3 pb-3">
                      <Flows period={period} line={l.number} />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
      <p className="m-0 px-5 py-3 text-[12px] text-faint">Formular: {report.form_source}</p>
    </Card>
  );
}

function ManualForm({ year, codes, existing, onDone }: { year: number; codes: Code[]; existing?: ManualValue; onDone: () => void }) {
  const create = useCreateManual();
  const update = useUpdateManual();
  const [code, setCode] = useState(existing?.code ?? "");
  const [amount, setAmount] = useState(existing?.amount.replace(".", ",") ?? "");
  const [note, setNote] = useState(existing?.note ?? "");
  const mutation = existing ? update : create;
  const fields = mutation.error instanceof ApiError ? mutation.error.fields : {};
  const sorted = [...codes].sort((a, b) => a.line - b.line);
  return (
    <form
      className="mt-3 flex flex-col gap-3 border border-line p-3"
      onSubmit={(e) => {
        e.preventDefault();
        const body = { code, amount: amount.trim().replace(/\./g, "").replace(",", "."), note: note.trim() || null };
        if (existing) update.mutate({ id: existing.id, ...body }, { onSuccess: onDone });
        else create.mutate({ year, ...body }, { onSuccess: onDone });
      }}
    >
      <div className="grid items-start gap-3 md:grid-cols-[2fr_140px_1fr]">
        <Field label="Zeile" error={fields.code}>
          {(id) => (
            <Select id={id} value={code} onChange={(e) => setCode(e.target.value)}>
              <option value="">Bitte wählen …</option>
              {sorted.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.line}: {c.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Betrag (€)" error={fields.amount} hint="Ausgaben positiv">
          {(id) => <Input id={id} value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} />}
        </Field>
        <Field label="Notiz" error={fields.note}>
          {(id) => <Input id={id} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </div>
      {mutation.error && Object.keys(fields).length === 0 && <ErrorBox message={mutation.error.message} />}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={mutation.isPending || !code || !amount.trim()}>
          Speichern
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

function ManualValues({ year, canManage }: { year: number; canManage: boolean }) {
  const { data } = useManualValues(year);
  const codes = useCodes(year).data ?? [];
  const remove = useDeleteManual();
  const dialog = useDialog();
  const [editing, setEditing] = useState<string | null>(null);
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Jahreswerte von Hand" sub="Pauschalen und Korrekturen; zählen nur für das ganze Jahr. AfA kommt aus dem Anlagenverzeichnis" />
        {canManage && editing !== "new" && (
          <Button onClick={() => setEditing("new")}>
            <Plus size={15} aria-hidden="true" /> Jahreswert
          </Button>
        )}
      </div>
      {editing === "new" && <ManualForm year={year} codes={codes} onDone={() => setEditing(null)} />}
      {data?.length === 0 && editing !== "new" && <p className="mt-3 mb-0 text-muted">Keine Jahreswerte erfasst.</p>}
      {!!data?.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.map((m) =>
            editing === m.id ? (
              <li key={m.id}>
                <ManualForm year={year} codes={codes} existing={m} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li key={m.id} className="flex items-center gap-3 border-t border-line-soft py-2 first:border-t-0">
                <span className="w-10 font-mono text-[12.5px] text-muted">{m.line ?? "–"}</span>
                <div className="min-w-0 flex-1">
                  <div>{m.code_label}</div>
                  {m.note && <div className="text-[12px] text-muted">{m.note}</div>}
                </div>
                <span className="whitespace-nowrap">{formatMoney(m.amount)}</span>
                {canManage && (
                  <span className="flex gap-1">
                    <IconButton label={`Jahreswert ${m.code_label} bearbeiten`} onClick={() => setEditing(m.id)}>
                      <Pencil size={15} aria-hidden="true" />
                    </IconButton>
                    <IconButton
                      label={`Jahreswert ${m.code_label} löschen`}
                      onClick={async () => {
                        const ok = await dialog.confirm({
                          title: "Jahreswert löschen?",
                          message: `„${m.code_label}“ wird aus dem Jahr entfernt.`,
                          confirmLabel: "Löschen",
                          danger: true,
                        });
                        if (ok) remove.mutate(m.id);
                      }}
                    >
                      <Trash2 size={15} aria-hidden="true" />
                    </IconButton>
                  </span>
                )}
              </li>
            ),
          )}
        </ul>
      )}
    </Card>
  );
}

function Closings({ report, canManage }: { report: Report; canManage: boolean }) {
  const { data } = useClosings(report.year);
  const close = useClose();
  const [form, setForm] = useState(false);
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thisYear = new Date().getFullYear();
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Abschluss" sub="Abgegebene EÜR festhalten: PDF mit Datum, spätere Abweichungen werden gemeldet" />
        {canManage && !form && report.year <= thisYear && (
          <Button onClick={() => setForm(true)}>
            <Lock size={15} aria-hidden="true" /> Jahr abschließen
          </Button>
        )}
      </div>
      {report.deviations.length > 0 && (
        <div className="mt-3 border border-warn/40 bg-warn-bg p-3 text-[13px] text-warn-text">
          <div className="font-semibold">Abweichungen seit dem Abschluss</div>
          <ul className="mt-1 mb-0 pl-4">
            {report.deviations.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </div>
      )}
      {form && (
        <form
          className="mt-3 flex flex-col gap-3 border border-line p-3"
          onSubmit={(e) => {
            e.preventDefault();
            close.mutate(
              { year: report.year, note: note.trim() || null, confirm_preliminary: confirm },
              { onSuccess: () => setForm(false) },
            );
          }}
        >
          <p className="m-0 text-[13px] text-muted">
            Abgeschlossen wird das ganze Jahr {report.year} mit dem heutigen Stand. Das PDF wird in der Dateiablage aufbewahrt.
          </p>
          <Field label="Notiz" hint="z. B. „mit der Steuererklärung übermittelt am …“">
            {(id) => <Input id={id} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          {report.preliminary && (
            <Checkbox label="Trotz offener Prüfungen (vorläufig) abschließen" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
          )}
          {close.error && <ErrorBox message={close.error.message} />}
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={close.isPending || (report.preliminary && !confirm)}>
              Abschließen
            </Button>
            <Button type="button" variant="ghost" onClick={() => setForm(false)}>
              Abbrechen
            </Button>
          </div>
        </form>
      )}
      {error && <ErrorBox message={error} />}
      {data?.length === 0 && !form && <p className="mt-3 mb-0 text-muted">Noch nicht abgeschlossen.</p>}
      {!!data?.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.map((c) => (
            <li key={c.id} className="flex items-center gap-3 border-t border-line-soft py-2 first:border-t-0">
              <div className="min-w-0 flex-1">
                <div>
                  {formatDate(c.closed_at)} · Gewinn/Verlust {formatMoney(c.profit)}
                  {c.preliminary && <span className="ml-2 text-[12px] text-warn-text">vorläufig</span>}
                </div>
                {c.note && <div className="text-[12px] text-muted">{c.note}</div>}
              </div>
              <IconButton
                label={`PDF des Abschlusses vom ${formatDate(c.closed_at)} herunterladen`}
                onClick={async () => {
                  setError(null);
                  try {
                    saveBlob(await http.blob(closingPdfUrl(c.id)), `EUeR-${c.year}-abgeschlossen-${c.closed_at.slice(0, 10)}.pdf`);
                  } catch (e) {
                    setError(e instanceof Error ? e.message : String(e));
                  }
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

export function EurPage() {
  const [params, setParams] = useSearchParams();
  const years = useYears().data;
  const year = Number(params.get("jahr")) || years?.current || new Date().getFullYear();
  const period: Period = { year, date_from: params.get("von") ?? undefined, date_to: params.get("bis") ?? undefined };
  const { data: report, error, isLoading, isFetching } = useReport(period);
  const canManage = useCan("buchhaltung.eur.manage");
  const [busy, setBusy] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  }

  async function download(kind: "pdf" | "lines" | "flows") {
    setBusy(true);
    setDownloadError(null);
    try {
      saveBlob(await http.blob(reportUrl(period, kind)), reportFilename(period, kind));
    } catch (e) {
      setDownloadError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const fields = error instanceof ApiError ? error.fields : {};
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Einnahmenüberschussrechnung</h1>
          <p className="mt-1 mb-0 text-muted">Anlage EÜR nach dem Zuflussprinzip, aus Rechnungen, Eingangsrechnungen und Bank</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy || !report} onClick={() => download("pdf")}>
            <Download size={15} aria-hidden="true" /> PDF
          </Button>
          <Button disabled={busy || !report} onClick={() => download("lines")}>
            <Download size={15} aria-hidden="true" /> CSV Zeilen
          </Button>
          <Button disabled={busy || !report} onClick={() => download("flows")}>
            <Download size={15} aria-hidden="true" /> CSV Einzelposten
          </Button>
        </div>
      </div>

      <div className="grid items-start gap-3 sm:grid-cols-[160px_180px_180px]">
        <Field label="Steuerjahr">
          {(id) => (
            <Select id={id} value={year} onChange={(e) => update({ jahr: e.target.value, von: null, bis: null })}>
              {(years?.years ?? [year]).map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Von" error={fields["query.date_from"]} hint="leer: ganzes Jahr">
          {(id) => <Input id={id} type="date" value={period.date_from ?? ""} onChange={(e) => update({ von: e.target.value })} />}
        </Field>
        <Field label="Bis" error={fields["query.date_to"]}>
          {(id) => <Input id={id} type="date" value={period.date_to ?? ""} onChange={(e) => update({ bis: e.target.value })} />}
        </Field>
      </div>

      {downloadError && <ErrorBox message={downloadError} />}
      {error && Object.keys(fields).length === 0 && <ErrorBox message={error.message} />}
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {report && (
        <div className={`flex flex-col gap-4 ${isFetching ? "opacity-70" : ""}`}>
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="text-[12px] tracking-[0.06em] text-muted">STEUERPFLICHTIGER GEWINN/VERLUST</div>
                <div className="text-2xl font-semibold">{formatMoney(report.profit)}</div>
                <div className="text-[12px] text-faint">
                  {formatDate(report.date_from)} – {formatDate(report.date_to)}
                </div>
              </div>
              <Status report={report} />
            </div>
          </Card>
          <Checks checks={report.checks} />
          <Lines key={`${report.year}-${report.date_from}-${report.date_to}`} report={report} period={period} />
          <div className="grid items-start gap-4 xl:grid-cols-2">
            <ManualValues year={report.year} canManage={canManage} />
            <Closings report={report} canManage={canManage} />
          </div>
        </div>
      )}
    </div>
  );
}
