import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, formatDate, formatMoney, http, Select } from "@auvo/core";

import { FintsFetch } from "./FintsFetch";
import {
  type ImportResult,
  importTable,
  isSmooth,
  type PaypalStatus,
  previewTable,
  type TablePreview,
  useAccounts,
  useBankMutation,
  usePaypalStatus,
} from "./api";
import { TableImport } from "./TableImport";

/** C24-Umsatzliste (seit 0.44): Kopfzeile mit Transaktionstyp und Kontonummer; sie gehört über die Kontonummer zur
 * Karte, eine Kontowahl braucht es nicht. */
export function isC24Header(head: string): boolean {
  const first = head.replace(/^\uFEFF/, "").split(/\r?\n/)[0] ?? "";
  return first.includes("Transaktionstyp") && first.includes("Kontonummer");
}

const isTable = (name: string) => /\.(csv|txt|xlsx)$/i.test(name);

/** Kontoauszug (CAMT), PayPal-Aktivitäten, C24-Umsätze oder die Umsatzliste einer anderen Bank hochladen; danach Zusammenfassung und (einmalig) die als privat
 * ausgeblendeten Buchungen. */
export function ImportCard() {
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [paypalId, setPaypalId] = useState("");
  const [c24, setC24] = useState(false);
  const [table, setTable] = useState<{ file: File; preview: TablePreview } | null>(null);
  const paypalAccounts = (useAccounts(false).data ?? []).filter((a) => a.kind === "paypal");
  // bei mehreren PayPal-Konten wählt man das Konto zur PayPal-CSV
  const choose = !!file && /\.csv$/i.test(file.name) && !c24 && paypalAccounts.length > 1;

  async function pick(f: File | null) {
    setFile(f);
    setTable(null);
    setC24(false);
    if (f && /\.csv$/i.test(f.name)) setC24(isC24Header(await f.slice(0, 4096).text()));
  }
  const upload = useBankMutation(async ({ f, accountId }: { f: File; accountId: string }) => {
    if (isTable(f.name)) {
      const preview = await previewTable(f, { account_id: null, layout: null });
      if (!preview.recognized) {
        if (isSmooth(preview)) return importTable(f, { account_id: preview.account_id, layout: preview.layout });
        setTable({ file: f, preview });
        return null;
      }
      if (paypalAccounts.length > 1 && !c24 && !accountId) throw new ApiError(422, "Bitte das PayPal-Konto wählen, zu dem die Datei gehört");
    }
    const form = new FormData();
    form.append("file", f);
    if (accountId) form.append("account_id", accountId);
    return http.upload<ImportResult>("/api/bank/imports", form);
  });

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setMessage(null);
    setTable(null);
    try {
      setResult(await upload.mutateAsync({ f: file, accountId: choose ? paypalId : "" }));
      setFile(null);
      setInputKey((k) => k + 1);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Kontoauszug einlesen"
        sub="CAMT.052 oder CAMT.053 (XML) aus dem Online-Banking, PayPal-Aktivitäten, C24-Umsätze oder die Umsatzliste jeder anderen Bank (CSV, Excel). Die Datei wird nicht gespeichert, private Buchungen auch nicht."
      />
      <form onSubmit={submit} className="flex flex-wrap items-center gap-3">
        <label className="sr-only" htmlFor="bank-file">
          Datei
        </label>
        <input
          key={inputKey}
          id="bank-file"
          type="file"
          accept=".xml,application/xml,text/xml,.csv,text/csv,.txt,.xlsx"
          onChange={(e) => void pick(e.target.files?.[0] ?? null)}
          className="text-[13px] text-muted"
        />
        {choose && (
          <>
            <label className="sr-only" htmlFor="bank-paypal">
              PayPal-Konto
            </label>
            <Select id="bank-paypal" value={paypalId} onChange={(e) => setPaypalId(e.target.value)}>
              <option value="">bei PayPal: Konto wählen …</option>
              {paypalAccounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.email})
                </option>
              ))}
            </Select>
          </>
        )}
        <Button type="submit" variant="primary" disabled={!file || upload.isPending}>
          {upload.isPending ? "Liest …" : "Einlesen"}
        </Button>
      </form>
      <ErrorBox message={message} />
      {table && (
        <TableImport
          key={table.file.name + table.file.lastModified}
          file={table.file}
          first={table.preview}
          onDone={(r) => {
            setTable(null);
            setResult(r);
          }}
          onCancel={() => setTable(null)}
        />
      )}
      <FintsFetch
        onResult={(r) => {
          setMessage(null);
          setResult(r);
        }}
      />
      <PaypalFetch
        onResult={(r) => {
          setMessage(null);
          setResult(r);
        }}
      />
      {result && <ImportSummary key={result.account_id + result.entries} result={result} onClose={() => setResult(null)} />}
    </Card>
  );
}

export function ImportSummary({ result, onClose }: { result: ImportResult; onClose: () => void }) {
  // früher privat, jetzt erkannt: schon angehakt
  const [chosen, setChosen] = useState<string[]>(() => result.private.filter((p) => p.recognized).map((p) => p.entry_hash));
  const [rule, setRule] = useState(true);
  const [taken, setTaken] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const promote = useBankMutation((body: unknown) => http.post<{ promoted: number }>("/api/bank/imports/promote", body));
  const remaining = result.private.filter((p) => !taken.includes(p.entry_hash));

  async function take() {
    setMessage(null);
    try {
      await promote.mutateAsync({
        account_id: result.account_id,
        items: result.private.filter((p) => chosen.includes(p.entry_hash)),
        rule,
      });
      setTaken([...taken, ...chosen]);
      setChosen([]);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  const recognized = result.private.filter((p) => p.recognized).length;
  const duplicates = result.private.filter((p) => p.duplicate).length;
  const privateCount = result.private.length - recognized - duplicates;
  const parts = [
    `${result.business} neue geschäftliche Buchung${result.business === 1 ? "" : "en"}` +
      (result.outgoing ? ` (davon ${result.outgoing} Ausgang${result.outgoing === 1 ? "" : "e"})` : ""),
    `${privateCount} privat ausgeblendet`,
    duplicates ? `${duplicates} vielleicht doppelt, nicht übernommen` : null,
    recognized ? `${recognized} früher privat, jetzt als geschäftlich erkannt` : null,
    result.private_rule ? `${result.private_rule} privat durch Regel (Bank → Regeln)` : null,
    result.fees ? `${result.fees} PayPal-Gebühr${result.fees === 1 ? "" : "en"} gleich gebucht` : null,
    result.known ? `${result.known} schon bekannt` : null,
    result.pending ? `${result.pending} vorgemerkt (kommen mit dem nächsten Auszug)` : null,
    result.other ? `${result.other} in anderer Währung oder ohne Betrag übersprungen` : null,
  ].filter(Boolean);

  return (
    <div role="status" className="flex flex-col gap-3 border border-line-soft bg-head p-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="font-semibold">
            {result.account_name}: {result.entries} Buchungen gelesen
          </div>
          <div className="text-muted">{parts.join(" · ")}</div>
          {result.balance !== null && (
            <div className="text-muted">
              Kontostand {formatMoney(result.balance)} am {formatDate(result.balance_date)}
            </div>
          )}
          {!!result.similar && (
            <div className="text-warn-text">
              {result.similar === 1 ? "Eine neue Buchung gleicht" : `${result.similar} neue Buchungen gleichen`} in Datum, Betrag
              und Konto einer früher eingelesenen. Bitte prüfen, ob sie doppelt {result.similar === 1 ? "ist" : "sind"}.
            </div>
          )}
        </div>
        <Button variant="ghost" onClick={onClose}>
          Schließen
        </Button>
      </div>
      {remaining.length > 0 && (
        <div className="flex flex-col gap-2">
          {duplicates > 0 && (
            <p className="m-0 text-[12.5px] text-warn-text">
              Vielleicht doppelt: Tag und Betrag gleichen einer Buchung, die schon eingelesen ist. Nur anhaken, wenn es wirklich
              eine weitere Zahlung ist.
            </p>
          )}
          {duplicates < result.private.length && <p className="m-0 text-[12.5px] text-muted">
            Als privat ausgeblendet. Diese Liste erscheint nur jetzt; danach bleibt von diesen Buchungen nur eine Prüfsumme.
            Geschäftliche anhaken und übernehmen{recognized ? " (früher private, die jetzt zu einem Beleg passen, sind schon angehakt)" : ""}:
          </p>}
          <ul className="m-0 flex list-none flex-col gap-1 p-0">
            {remaining.map((p) => (
              <li key={p.entry_hash} className="flex items-start gap-3 border-t border-line-soft pt-1.5">
                <input
                  type="checkbox"
                  aria-label={`Buchung vom ${formatDate(p.booking_date)} über ${formatMoney(p.amount)} übernehmen`}
                  checked={chosen.includes(p.entry_hash)}
                  onChange={(e) =>
                    setChosen(e.target.checked ? [...chosen, p.entry_hash] : chosen.filter((h) => h !== p.entry_hash))
                  }
                  className="mt-1 size-4 accent-[var(--color-accent)]"
                />
                <div className="min-w-0 flex-1">
                  <div>
                    {formatDate(p.booking_date)} · <span className="tabular-nums">{formatMoney(p.amount)}</span> ·{" "}
                    {p.counterparty_name || p.counterparty_email || "ohne Namen"}
                  </div>
                  <div className="truncate text-[12.5px] text-muted">{p.remittance || p.info}</div>
                  {p.duplicate && <div className="text-[12px] text-warn-text">Vielleicht doppelt</div>}
                  {p.recognized && <div className="text-[12px] text-good-text">Früher privat, jetzt als geschäftlich erkannt</div>}
                </div>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={take} disabled={chosen.length === 0 || promote.isPending}>
              Als geschäftlich übernehmen
            </Button>
            <Checkbox label="Gegenkonten als geschäftlich merken" checked={rule} onChange={(e) => setRule(e.target.checked)} />
          </div>
          <ErrorBox message={message} />
        </div>
      )}
    </div>
  );
}

const dateTime = (iso: string) => new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });

/** Stand des Abrufs über die PayPal-API und Knopf „PayPal abrufen“ (seit 0.45); nur sichtbar, wenn in den
 * Einstellungen eingerichtet. */
export function PaypalFetch({ onResult }: { onResult: (r: ImportResult) => void }) {
  const status = usePaypalStatus();
  const [message, setMessage] = useState<string | null>(null);
  const fetchNow = useBankMutation(() => http.post<ImportResult>("/api/bank/paypal/fetch", {}));
  const s: PaypalStatus | undefined = status.data;
  if (!s?.enabled) return null;

  async function run() {
    setMessage(null);
    try {
      onResult(await fetchNow.mutateAsync(undefined));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[13px] font-semibold">PayPal-API{s.account_name && ` · ${s.account_name}`}</span>
        <span className="text-[13px] text-muted">
          {s.problem
            ? s.problem
            : [
                s.automatic ? "stündlich automatisch" : "nur von Hand (Konto nicht rein geschäftlich)",
                s.last_import_at ? `zuletzt eingelesen ${dateTime(s.last_import_at)}` : "noch nicht abgerufen",
              ].join(" · ")}
        </span>
        {!s.problem && (
          <Button onClick={run} disabled={fetchNow.isPending}>
            {fetchNow.isPending ? "Ruft ab …" : "PayPal abrufen"}
          </Button>
        )}
      </div>
      {s.automatic && s.error && <ErrorBox message={`Letzter automatischer Abruf: ${s.error}`} />}
      <ErrorBox message={message} />
    </div>
  );
}
