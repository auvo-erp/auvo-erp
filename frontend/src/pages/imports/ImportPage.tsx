import { CheckCircle2, Download, FileDown, FlaskConical } from "lucide-react";
import { useState } from "react";

import {
  downloadTemplate,
  type EntryStatus,
  type ImportEntry,
  type ImportKind,
  type ImportPreview,
  type ImportReport,
  type ImportSettings,
  reportCsv,
  STATUS_LABEL,
  useImportKinds,
  useImportPreview,
  useImportRun,
} from "../../api/imports";
import { saveBlob } from "../../api/http";
import { useDialog } from "../../components/dialog";
import { Badge, type BadgeTone } from "../../components/feedback";
import { Button, Checkbox, ErrorBox, Field, Segmented, Select } from "../../components/form";
import { FilterChips, Pagination } from "../../components/listing";
import { Card, CardTitle } from "../../components/ui";

const PAGE = 50;
const TONE: Record<EntryStatus, BadgeTone> = {
  created: "good",
  changed: "info",
  unchanged: "neutral",
  skipped: "neutral",
  rejected: "warn",
};
const STATUSES = Object.keys(STATUS_LABEL) as EntryStatus[];

export function ImportPage() {
  const kinds = useImportKinds();
  const [chosen, setChosen] = useState<string>();
  const kind = kinds.data?.find((k) => k.key === chosen) ?? kinds.data?.[0];

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Import</h1>
        <p className="mt-1 mb-0 text-muted">
          Vorhandene Daten aus einer CSV- oder Excel-Datei übernehmen. Ein Probelauf zeigt vorher, was passiert.
        </p>
      </div>
      <ErrorBox message={kinds.error?.message} />
      {kinds.isLoading && <p className="text-muted">Lädt …</p>}
      {kinds.data?.length === 0 && (
        <p className="text-muted">Zum Importieren fehlt dir das Schreibrecht für Kunden oder Artikel.</p>
      )}
      {kind && (
        <>
          {kinds.data!.length > 1 && (
            <div>
              <Segmented
                label="Was importieren?"
                value={kind.key}
                options={kinds.data!.map((k) => ({ value: k.key, label: k.label }))}
                onChange={setChosen}
              />
            </div>
          )}
          <Assistant key={kind.key} kind={kind} />
        </>
      )}
    </div>
  );
}

/** Datei wählen → Spalten zuordnen → Probelauf → übernehmen. */
function Assistant({ kind }: { kind: ImportKind }) {
  const preview = useImportPreview();
  const [file, setFile] = useState<File>();
  const [problem, setProblem] = useState<string>();

  async function choose(picked: File | undefined) {
    setProblem(undefined);
    preview.reset();
    setFile(undefined);
    if (!picked) return;
    if (picked.size > kind.max_bytes) {
      setProblem(`Datei ist zu groß (höchstens ${Math.floor(kind.max_bytes / 1024 / 1024)} MB)`);
      return;
    }
    try {
      // Inhalt festhalten: Wird die Datei später in Excel geändert, könnte der Browser sie nicht mehr senden
      const copy = new File([await picked.arrayBuffer()], picked.name, { type: picked.type });
      setFile(copy);
      preview.mutate({ kind: kind.key, file: copy });
    } catch {
      setProblem("Datei lässt sich nicht lesen. Ist sie noch in Excel geöffnet?");
    }
  }

  return (
    <>
      <Card className="flex flex-col gap-3">
        <CardTitle title="1. Datei wählen" sub={kind.description} />
        <Field
          label="CSV- oder Excel-Datei (.xlsx)"
          hint={`Erste Zeile: Überschriften. Höchstens ${kind.max_rows.toLocaleString("de-DE")} Zeilen. Die Datei wird nicht gespeichert.`}
        >
          {(id) => (
            <input
              id={id}
              type="file"
              accept=".csv,.txt,.tsv,.xlsx,text/csv"
              className="w-full min-w-0 text-[13px]"
              onChange={(e) => choose(e.target.files?.[0])}
            />
          )}
        </Field>
        <div>
          <Button
            variant="ghost"
            onClick={() => downloadTemplate(kind).catch((e: Error) => setProblem(e.message))}
          >
            <FileDown size={15} aria-hidden="true" /> Leere Mustertabelle
          </Button>
        </div>
        {preview.isPending && (
          <p role="status" className="m-0 text-muted">
            Datei wird gelesen …
          </p>
        )}
        <ErrorBox message={problem ?? preview.error?.message} />
      </Card>
      {file && preview.data && <Mapping key={preview.submittedAt} kind={kind} file={file} preview={preview.data} />}
    </>
  );
}

function Mapping({ kind, file, preview }: { kind: ImportKind; file: File; preview: ImportPreview }) {
  const [settings, setSettings] = useState<ImportSettings>(() => ({
    mapping: Object.fromEntries(preview.file_columns.filter((c) => c.target).map((c) => [c.index, c.target!])),
    options: preview.options,
    update: false,
    release: [],
  }));
  const run = useImportRun();
  const dialog = useDialog();
  const report = run.data;
  const applied = report?.applied === true;
  const used = new Set(Object.values(settings.mapping));
  const groups = [...new Set(preview.columns.map((c) => c.group))];
  const unmapped = preview.file_columns.filter((c) => !settings.mapping[c.index]).length;

  /** Jede Änderung macht den letzten Probelauf ungültig. */
  function change(next: Partial<ImportSettings>) {
    setSettings((s) => ({ ...s, release: [], ...next }));
    run.reset();
  }

  function assign(index: number, target: string) {
    const mapping = { ...settings.mapping };
    if (target) mapping[index] = target;
    else delete mapping[index];
    change({ mapping });
  }

  function start(next: ImportSettings, final: boolean) {
    run.mutate({ kind: kind.key, file, ...next, apply: final });
  }

  function release(lines: number[]) {
    const next = { ...settings, release: lines };
    setSettings(next);
    start(next, false);
  }

  async function apply() {
    const { created, changed } = report!.counts;
    const parts = [created && `${created} neu anlegen`, changed && `${changed} ändern`].filter(Boolean);
    const ok = await dialog.confirm({
      title: `${kind.label}: ${parts.join(", ")}?`,
      message:
        "Ein Import lässt sich nicht als Ganzes zurücknehmen. Bei vielen Daten vorher prüfen, ob es eine aktuelle Sicherung gibt.",
      confirmLabel: "Übernehmen",
    });
    if (ok) start(settings, true);
  }

  return (
    <>
      <Card className="flex flex-col gap-4">
        <CardTitle
          title="2. Spalten zuordnen"
          sub={`${preview.rows.toLocaleString("de-DE")} Zeilen gelesen. Die Zuordnung wird beim Übernehmen für die nächste Datei gemerkt.`}
        />
        {preview.notes.map((n) => (
          <p key={n} className="m-0 text-[12.5px] text-muted">
            {n}
          </p>
        ))}
        <ul className="m-0 grid list-none grid-cols-1 gap-x-6 gap-y-4 p-0 lg:grid-cols-2">
          {preview.file_columns.map((c) => {
            const target = settings.mapping[c.index];
            return (
              <li key={c.index} className="min-w-0">
                <Field label={c.header} hint={preview.columns.find((t) => t.key === target)?.hint || undefined}>
                  {(id) => (
                    <Select
                      id={id}
                      value={target ?? ""}
                      disabled={run.isPending || applied}
                      className={target ? "" : "text-muted"}
                      onChange={(e) => assign(c.index, e.target.value)}
                    >
                      <option value="">Nicht übernehmen</option>
                      {groups.map((g) => (
                        <optgroup key={g} label={g}>
                          {preview.columns
                            .filter((t) => t.group === g)
                            .map((t) => (
                              <option key={t.key} value={t.key} disabled={!t.repeat && used.has(t.key) && t.key !== target}>
                                {t.label}
                              </option>
                            ))}
                        </optgroup>
                      ))}
                    </Select>
                  )}
                </Field>
                <p className="mt-1 mb-0 truncate text-[12px] text-faint">
                  {c.samples.length ? `z. B. ${c.samples.join(" · ")}` : "leer"}
                </p>
              </li>
            );
          })}
        </ul>
        {unmapped > 0 && (
          <p className="m-0 text-[12.5px] text-muted">
            {unmapped === 1 ? "Eine Spalte wird" : `${unmapped} Spalten werden`} nicht übernommen.
          </p>
        )}
      </Card>

      <Card className="flex flex-col gap-4">
        <CardTitle title="3. Prüfen und übernehmen" sub="Der Probelauf ändert nichts. Fehlerhafte Zeilen bleiben draußen." />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {kind.options.map((o) => (
            <Field key={o.key} label={o.label} hint={o.hint}>
              {(id) => (
                <Select
                  id={id}
                  value={settings.options[o.key] ?? o.default}
                  disabled={run.isPending || applied}
                  onChange={(e) => change({ options: { ...settings.options, [o.key]: e.target.value } })}
                >
                  {o.choices.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ))}
          <Field
            label="Nummer gibt es schon"
            hint="Aktualisiert werden nur zugeordnete, gefüllte Spalten. Nichts wird geleert oder gelöscht."
          >
            {(id) => (
              <Select
                id={id}
                value={settings.update ? "update" : "skip"}
                disabled={run.isPending || applied}
                onChange={(e) => change({ update: e.target.value === "update" })}
              >
                <option value="skip">überspringen</option>
                <option value="update">aktualisieren</option>
              </Select>
            )}
          </Field>
        </div>
        {!applied && (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant={report ? "secondary" : "primary"}
              disabled={run.isPending || used.size === 0}
              onClick={() => start(settings, false)}
            >
              <FlaskConical size={15} aria-hidden="true" /> Probelauf
            </Button>
            {report && (
              <Button
                variant="primary"
                disabled={run.isPending || report.counts.created + report.counts.changed === 0}
                onClick={apply}
              >
                <Download size={15} aria-hidden="true" /> Übernehmen
              </Button>
            )}
          </div>
        )}
        {run.isPending && (
          <p role="status" className="m-0 text-muted">
            {run.variables.apply ? "Übernahme" : "Probelauf"} läuft …
            {preview.rows > 1000 && " Bei vielen Zeilen dauert das bis zu einigen Minuten, bitte die Seite offen lassen."}
          </p>
        )}
        <ErrorBox message={run.error?.message} />
        {report && <Report report={report} released={settings.release} onRelease={release} />}
      </Card>
    </>
  );
}

function Report({
  report,
  released,
  onRelease,
}: {
  report: ImportReport;
  released: number[];
  onRelease: (lines: number[]) => void;
}) {
  const [status, setStatus] = useState<EntryStatus>();
  const [offset, setOffset] = useState(0);
  const [marked, setMarked] = useState<number[]>([]);
  const entries = status ? report.entries.filter((e) => e.status === status) : report.entries;
  const waiting = report.entries.filter((e) => e.release);

  return (
    <div className="flex flex-col gap-3 border-t border-line-soft pt-4">
      <p role="status" className="m-0 flex items-center gap-2 font-semibold">
        {report.applied && <CheckCircle2 size={16} aria-hidden="true" className="text-good" />}
        {report.applied ? "Übernommen" : "Probelauf, noch nichts geändert"}
      </p>
      {report.notes.map((n) => (
        <p key={n} className="m-0 text-[12.5px]">
          {n}
        </p>
      ))}
      {!report.applied && waiting.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 border border-info-line bg-info-bg px-3 py-2 text-[12.5px]">
          <span className="min-w-0 flex-1 basis-60">
            {waiting.length === 1 ? "Eine mögliche Dublette bleibt" : `${waiting.length} mögliche Dubletten bleiben`} draußen.
            Unten anhaken, was trotzdem neu angelegt werden soll.
          </span>
          <Button variant="ghost" onClick={() => setMarked(marked.length ? [] : waiting.map((e) => e.line))}>
            {marked.length ? "Keine" : "Alle"} anhaken
          </Button>
          <Button disabled={marked.length === 0} onClick={() => onRelease([...released, ...marked])}>
            {marked.length || ""} freigeben und neu prüfen
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <FilterChips
          label="Ergebnis"
          value={status}
          onChange={(v) => {
            setStatus(v);
            setOffset(0);
          }}
          options={[
            { value: undefined, label: "Alle", count: report.entries.length },
            ...STATUSES.filter((s) => report.counts[s] > 0).map((s) => ({
              value: s,
              label: STATUS_LABEL[s],
              count: report.counts[s],
            })),
          ]}
        />
        <Button
          variant="ghost"
          onClick={() => saveBlob(new Blob([reportCsv(report)], { type: "text/csv;charset=utf-8" }), "Importbericht.csv")}
        >
          <FileDown size={15} aria-hidden="true" /> Bericht als CSV
        </Button>
      </div>
      <ul className="m-0 flex list-none flex-col p-0">
        {entries.slice(offset, offset + PAGE).map((e, i) => (
          <Row
            key={`${offset + i}-${e.line}`}
            entry={e}
            selectable={!report.applied && e.release}
            checked={marked.includes(e.line)}
            onCheck={(on) => setMarked((m) => (on ? [...m, e.line] : m.filter((x) => x !== e.line)))}
          />
        ))}
      </ul>
      <Pagination offset={offset} limit={PAGE} total={entries.length} onChange={setOffset} />
    </div>
  );
}

function Row({
  entry: e,
  selectable,
  checked,
  onCheck,
}: {
  entry: ImportEntry;
  selectable: boolean;
  checked: boolean;
  onCheck: (on: boolean) => void;
}) {
  return (
    <li className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 border-t border-line-soft py-2 text-[13px] md:grid-cols-[5rem_8rem_minmax(0,14rem)_8rem_minmax(0,1fr)]">
      <span className="text-muted tabular-nums max-md:order-3">
        Zeile {e.line}
        {e.lines > 1 && <span className="text-faint"> (+{e.lines - 1})</span>}
      </span>
      <span className="font-mono max-md:order-4 max-md:text-right">{e.ref || "–"}</span>
      <span className="min-w-0 font-semibold break-words max-md:order-1">{e.name || "ohne Namen"}</span>
      <span className="max-md:order-2">
        <Badge tone={TONE[e.status]}>{STATUS_LABEL[e.status]}</Badge>
      </span>
      <div className="min-w-0 break-words max-md:order-5 max-md:col-span-2">
        {e.changes.length > 0 && <div className="text-muted">Geändert: {e.changes.join(", ")}</div>}
        {e.messages.map((m) => (
          <div key={m} className={e.status === "rejected" ? "text-warn-text" : ""}>
            {m}
          </div>
        ))}
        {selectable && (
          <Checkbox label="Trotzdem neu anlegen" checked={checked} onChange={(ev) => onCheck(ev.target.checked)} />
        )}
      </div>
    </li>
  );
}
