import { Download, FileUp, Mail, RotateCcw, Trash2, Upload } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";

import {
  Button,
  Card,
  ErrorBox,
  formatDate,
  formatMoney,
  http,
  FilterChips,
  IconButton,
  Link,
  Pagination,
  saveBlob,
  SearchBar,
  useCan,
  useDialog,
  useListParams,
} from "@auvo/core";

import {
  checkFiles,
  apiStatus,
  FILTERS,
  type Import,
  type Mailbox,
  nextStep,
  type Filter,
  invoiceLink,
  type Status,
  statusLabel,
  useAction,
  useImports,
  useMailbox,
  useRemove,
  useUpload,
} from "./importApi";

const PAGE = 50;
const SOURCE: Record<Import["source"], string> = { upload: "Upload", mail: "Postfach", inbox: "Posteingang" };
const STYLE: Record<Status, string> = {
  pending: "border-line text-muted",
  imported: "border-good bg-good-bg text-good-text",
  duplicate: "border-warn bg-warn-bg text-warn-text",
  unrecognized: "border-warn text-warn-text",
  error: "border-warn bg-warn-bg text-warn-text",
};

/** Übernommene: gebucht grün, Entwurf neutral, storniert oder gelöscht blass */
function badgeStyle(x: Import): string {
  if (x.status !== "imported" || !x.invoice_state) return STYLE[x.status];
  if (x.invoice_state === "booked") return STYLE.imported;
  if (x.invoice_state === "draft") return "border-line text-text";
  return "border-line text-faint";
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return `${formatDate(iso.slice(0, 10))} ${d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`;
}

export function ImportPage() {
  const canWrite = useCan("eingangsrechnungen.import.write");
  const canDraft = useCan("eingangsrechnungen.write");
  const params = useListParams();
  const q = params.get("q") ?? "";
  const status = params.get("status") as Filter | undefined;
  const offset = params.offset;

  const list = useImports({ q: q || undefined, status: apiStatus(status), limit: PAGE, offset });
  const mailbox = useMailbox();
  const counts = list.data?.counts ?? {};
  const allCount = Object.entries(counts).reduce((a, [k, n]) => (k === "open" || k === "booked" ? a : a + (n ?? 0)), 0);
  const count = (f: Filter | undefined) => (f === undefined ? (counts.open ?? 0) : f === "all" ? allCount : (counts[f] ?? 0));

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Rechnungsimport</h1>
        <p className="mt-1 mb-0 text-muted">
          Lieferantenrechnungen als PDF oder E-Rechnung (XRechnung, ZUGFeRD) einlesen. Erkannte Rechnungen werden Entwürfe in
          den <Link to="/eingangsrechnungen?status=draft">Eingangsrechnungen</Link>.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        {canWrite && canDraft ? (
          <UploadCard />
        ) : (
          <Card>
            <p className="m-0 text-muted">
              Hochladen und Übernehmen braucht die Rechte „Rechnungen importieren“ und „Eingangsrechnungen erfassen“.
            </p>
          </Card>
        )}
        <MailboxCard mailbox={mailbox.data} error={mailbox.error?.message} />
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => params.set({ q: v })}
          label="Importe durchsuchen"
          placeholder="Datei, Lieferant, Rechnungsnummer, Absender …"
        />
        <FilterChips
          label="Status"
          options={FILTERS.map((f) => ({ value: f.status, label: f.label, count: count(f.status) }))}
          value={status}
          onChange={(v) => params.set({ status: v })}
        />
      </div>

      <Card className="overflow-x-auto p-0">
        {list.isError && <p className="m-5 text-warn-text">{list.error.message}</p>}
        <table className={`w-full min-w-[900px] border-collapse text-[13px] ${list.isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">EINGANG</th>
              <th className="px-3 py-2.5 font-semibold">DATEI</th>
              <th className="px-3 py-2.5 font-semibold">LIEFERANT / RECHNUNG</th>
              <th className="px-3 py-2.5 text-right font-semibold">BRUTTO</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-4 py-2.5 text-right font-semibold">
                <span className="sr-only">Aktionen</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {list.isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {list.data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-muted">
                  {q || status ? "Keine Treffer." : allCount ? "Nichts zu prüfen." : "Noch nichts eingelesen."}
                </td>
              </tr>
            )}
            {list.data?.items.map((x) => (
              <ImportRow key={x.id} item={x} canAct={canWrite && canDraft} canRemove={canWrite} />
            ))}
          </tbody>
        </table>
        {list.data && (
          <div className="border-t border-line-soft px-4 py-2 text-[12.5px] empty:hidden">
            <Pagination offset={offset} limit={PAGE} total={list.data.total} onChange={params.setOffset} />
          </div>
        )}
      </Card>
    </div>
  );
}

function UploadCard() {
  const upload = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [rejected, setRejected] = useState<{ filename: string; message: string }[]>([]);
  const [done, setDone] = useState<{ text: string; drafts: number } | null>(null);

  async function send(list: FileList | null) {
    if (!list || list.length === 0) return;
    const { ok, rejected: bad } = checkFiles(Array.from(list));
    setDone(null);
    setRejected(bad);
    if (ok.length === 0) return;
    try {
      const result = await upload.mutateAsync(ok);
      setRejected([...bad, ...result.errors]);
      const imported = result.items.filter((i) => i.status === "imported").length;
      const check = result.items.length - imported;
      setDone({
        text: `${result.items.length} eingelesen: ${imported} als Entwurf übernommen` + (check ? `, ${check} zu prüfen` : "") + ".",
        drafts: imported,
      });
    } catch {
      // Fehler zeigt ErrorBox
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void send(e.dataTransfer.files);
  }

  return (
    <Card>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-2.5 border border-dashed px-4 py-6 text-center ${
          dragging ? "border-accent bg-head" : "border-line"
        }`}
      >
        <FileUp size={22} aria-hidden="true" className="text-faint" />
        <span className="text-muted">PDF- und XML-Dateien hierher ziehen (je höchstens 20 MB)</span>
        <Button variant="primary" disabled={upload.isPending} onClick={() => input.current?.click()}>
          <Upload size={15} aria-hidden="true" /> {upload.isPending ? "Wird eingelesen …" : "Dateien auswählen"}
        </Button>
        <input
          ref={input}
          type="file"
          multiple
          accept=".pdf,.xml,application/pdf,application/xml,text/xml"
          className="hidden"
          aria-label="Rechnungen auswählen"
          onChange={(e) => {
            void send(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      <div aria-live="polite" className="mt-3 flex flex-col gap-1.5 empty:hidden">
        <ErrorBox message={upload.error?.message} />
        {done && (
          <p className="m-0 text-good-text">
            {done.text}
            {done.drafts > 0 && (
              <>
                {" "}
                <Link to="/eingangsrechnungen?status=draft">Entwürfe ansehen</Link>
              </>
            )}
          </p>
        )}
        {rejected.length > 0 && (
          <ul className="m-0 list-none p-0 text-[12.5px] text-warn-text">
            {rejected.map((r, i) => (
              <li key={`${r.filename}-${i}`}>
                {r.filename}: {r.message}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function MailboxCard({ mailbox, error }: { mailbox: Mailbox | undefined; error: string | undefined }) {
  const canManage = useCan("system.modules.manage");
  return (
    <Card>
      <h2 className="mt-0 mb-2 flex items-center gap-2 text-[14px] font-semibold">
        <Mail size={16} aria-hidden="true" /> Postfach
      </h2>
      {error && <p className="m-0 text-warn-text">{error}</p>}
      {mailbox && !mailbox.enabled && <p className="m-0 text-muted">Abholen ist ausgeschaltet.</p>}
      {mailbox?.enabled && (
        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[13px]">
          <dt className="text-muted">Server</dt>
          <dd className="m-0 break-all">{mailbox.host}</dd>
          <dt className="text-muted">Zuletzt abgeholt</dt>
          <dd className="m-0">
            {mailbox.last_success_at ? formatDateTime(mailbox.last_success_at) : "noch nie"}
            {mailbox.result ? ` (${mailbox.result} neu)` : ""}
          </dd>
        </dl>
      )}
      {mailbox?.enabled && mailbox.error && (
        <p className="mt-2 mb-0 text-[12.5px] text-warn-text">Letzter Lauf gescheitert: {mailbox.error}</p>
      )}
      {canManage && (
        <p className="mt-3 mb-0 text-[12.5px]">
          <Link to="/system/module/eingangsrechnungen">Postfach einrichten</Link>
        </p>
      )}
    </Card>
  );
}

function ImportRow({ item: x, canAct, canRemove }: { item: Import; canAct: boolean; canRemove: boolean }) {
  const dialog = useDialog();
  const action = useAction();
  const remove = useRemove();
  const [error, setError] = useState<string | null>(null);
  const busy = action.isPending || remove.isPending;
  const step = nextStep(x);
  const link = invoiceLink(x);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function download() {
    await run(async () => saveBlob(await http.blob(`/api/eingangsrechnungen/import/imports/${x.id}/file`), x.filename));
  }

  return (
    <tr className="border-t border-line-soft align-top hover:bg-card-hover">
      <td className="px-4 py-3 text-muted">
        {formatDateTime(x.received_at ?? x.created_at)}
        <div className="text-[11.5px] text-faint">{SOURCE[x.source]}</div>
      </td>
      <td className="max-w-[260px] px-3 py-3">
        <span className="break-all">{x.filename}</span>
        {x.attachments.length > 0 && <div className="text-[11.5px] text-faint">+ {x.attachments.join(", ")}</div>}
        {x.format_label && <div className="text-[11.5px] text-faint">{x.format_label}</div>}
        {x.mail_subject && (
          <div className="text-[11.5px] break-all text-faint" title={x.mail_from ?? undefined}>
            Mail: {x.mail_path ? <Link to={x.mail_path} className="text-accent underline">{x.mail_subject}</Link> : x.mail_subject}
          </div>
        )}
      </td>
      <td className="px-3 py-3">
        <span className="font-semibold">{x.supplier_name || "–"}</span>
        {x.invoice_number && <div className="text-[12px] text-faint">Nr. {x.invoice_number}</div>}
      </td>
      <td className="px-3 py-3 text-right tabular-nums">{x.total_gross ? formatMoney(x.total_gross) : "–"}</td>
      <td className="max-w-[320px] px-3 py-3">
        <span className={`inline-block border px-2.5 py-0.5 text-[11.5px] font-semibold ${badgeStyle(x)}`}>
          {statusLabel(x)}
        </span>
        {x.message && <div className="mt-1 text-[12px] text-muted">{x.message}</div>}
        {step && <div className="mt-1 text-[12px] text-faint">{step}</div>}
        {error && (
          <div role="alert" className="mt-1 text-[12px] text-warn-text">
            {error}
          </div>
        )}
      </td>
      <td className="px-4 py-3">
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          {link && (
            <Link to={link.to} className="text-[12.5px] whitespace-nowrap">
              {link.label}
            </Link>
          )}
          {canAct && x.can_accept && (
            <Button variant="secondary" disabled={busy} onClick={() => run(() => action.mutateAsync({ id: x.id, action: "accept" }))}>
              {x.status === "duplicate" ? "Trotzdem übernehmen" : "Als leeren Entwurf übernehmen"}
            </Button>
          )}
          {canAct && x.status !== "imported" && x.has_file && (
            <IconButton
              label="Erneut versuchen"
              onClick={() => {
                if (!busy) void run(() => action.mutateAsync({ id: x.id, action: "retry" }));
              }}
            >
              <RotateCcw size={15} />
            </IconButton>
          )}
          {x.has_file && (
            <IconButton label="Datei herunterladen" onClick={() => void download()}>
              <Download size={15} />
            </IconButton>
          )}
          {canRemove && (
            <IconButton
              label="Entfernen"
              onClick={async () => {
                if (busy) return;
                const ok = await dialog.confirm({
                  title: `„${x.filename}“ aus der Liste entfernen?`,
                  message: x.status === "imported" ? "Der Entwurf in den Eingangsrechnungen bleibt." : "Die Datei wird gelöscht.",
                  confirmLabel: "Entfernen",
                  danger: true,
                });
                if (ok) void run(() => remove.mutateAsync(x.id));
              }}
            >
              <Trash2 size={15} />
            </IconButton>
          )}
        </div>
      </td>
    </tr>
  );
}
