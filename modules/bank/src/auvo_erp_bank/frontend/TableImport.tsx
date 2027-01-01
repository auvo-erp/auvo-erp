import { AlertTriangle } from "lucide-react";
import { useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, Field, formatDate, formatMoney, Select } from "@auvo/core";

import {
  type ImportResult,
  importTable,
  needsConfirm,
  previewTable,
  type TableLayout,
  type TablePreview,
  type TableResult,
  useAccounts,
  useBankMutation,
} from "./api";

type Props = { file: File; first: TablePreview; onDone: (r: ImportResult) => void; onCancel: () => void };

/** Umsatzliste einer beliebigen Bank (seit 0.99): Konto wählen, Spalten zuordnen, Vorschau, einlesen. */
export function TableImport({ file, first, onDone, onCancel }: Props) {
  const accounts = (useAccounts(false).data ?? []).filter((a) => a.kind !== "paypal");
  const [preview, setPreview] = useState(first);
  const [accountId, setAccountId] = useState(first.account_id ?? "");
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = useBankMutation((layout: TableLayout) => importTable(file, { account_id: accountId, layout, confirm }));
  const layout = preview.layout!;
  const result = preview.result;
  const warn = !!result && needsConfirm(result);

  /** Vorschau neu rechnen; ohne `next` sucht der Server die Zuordnung des Kontos. */
  async function refresh(account: string, next: TableLayout | null) {
    setBusy(true);
    setMessage(null);
    setConfirm(false);
    try {
      setPreview(await previewTable(file, { account_id: account || null, layout: next }));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  }

  function assign(index: number, key: string) {
    const mapping = { ...layout.mapping };
    const repeat = preview.targets.find((t) => t.key === key)?.repeat;
    // jede Bedeutung gibt es einmal: die neue Spalte übernimmt sie
    if (!repeat) for (const [i, k] of Object.entries(mapping)) if (k === key) delete mapping[i];
    if (key) mapping[index] = key;
    else delete mapping[index];
    void refresh(accountId, { ...layout, mapping });
  }

  async function submit() {
    setMessage(null);
    try {
      onDone(await save.mutateAsync(layout));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        title="Umsatzliste zuordnen"
        sub={
          first.guessed
            ? "Die Spalten kennt AuVo schon. In der Datei steht keine IBAN: Bitte nur prüfen, ob das Konto stimmt."
            : "Bitte prüfen, was in welcher Spalte steht. AuVo merkt sich das für dieses Konto; gespeichert werden nur die Überschriften, nicht die Datei."
        }
      />
      <div className="grid items-start gap-3 md:grid-cols-2">
        <Field label="Konto" hint={accounts.length === 0 ? "Zuerst unter Bank → Konten ein Konto anlegen" : undefined}>
          {(id) => (
            <Select
              id={id}
              value={accountId}
              disabled={busy}
              onChange={(e) => {
                setAccountId(e.target.value);
                void refresh(e.target.value, null);
              }}
            >
              <option value="">Konto wählen …</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.iban ? `${a.name} (${a.iban})` : a.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Zeile mit den Überschriften">
          {(id) => (
            <Select
              id={id}
              value={layout.header}
              disabled={busy}
              onChange={(e) => void refresh(accountId, { header: Number(e.target.value), mapping: {}, flip: layout.flip })}
            >
              {preview.first_lines.map((line, i) => (
                <option key={line} value={i}>
                  {line}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>

      <ul className="m-0 flex list-none flex-col p-0" aria-label="Spalten der Datei">
        {preview.columns.map((c) => (
          <li key={c.index} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line-soft py-2 first:border-t-0">
            <div className="min-w-0 flex-[1_1_220px]">
              <div className="font-semibold break-words">{c.header}</div>
              <div className="truncate text-[12.5px] text-muted">{c.samples.join(" · ") || "leer"}</div>
            </div>
            <div className="w-64 max-w-full">
              <Select
                aria-label={`Bedeutung von ${c.header}`}
                value={layout.mapping[c.index] ?? ""}
                disabled={busy}
                onChange={(e) => assign(c.index, e.target.value)}
              >
                <option value="">Nicht übernehmen</option>
                {preview.targets.map((t) => (
                  <option key={t.key} value={t.key}>
                    {t.label}
                  </option>
                ))}
              </Select>
            </div>
          </li>
        ))}
      </ul>
      <Checkbox
        label="Vorzeichen umkehren (z. B. wenn Ausgaben einer Kreditkarte ohne Minus stehen)"
        checked={layout.flip}
        disabled={busy}
        onChange={(e) => void refresh(accountId, { ...layout, flip: e.target.checked })}
      />

      {preview.problem && <p className="m-0 text-warn-text">{preview.problem}</p>}
      {result && <Preview result={result} />}
      {warn && (
        <Checkbox label="Geprüft, trotzdem einlesen" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
      )}
      <ErrorBox message={message} />
      <div className="flex flex-wrap gap-2">
        <Button
          variant="primary"
          disabled={busy || save.isPending || !accountId || !result?.rows || (warn && !confirm)}
          onClick={() => void submit()}
        >
          {save.isPending ? "Liest …" : `${result?.rows ?? 0} Buchungen einlesen`}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Abbrechen
        </Button>
      </div>
    </Card>
  );
}

const BALANCE = {
  ok: "Die Beträge passen zu den Kontoständen in der Datei.",
  flipped: "Die Vorzeichen sind vertauscht: Laut Kontostand ist es genau umgekehrt. Bitte „Vorzeichen umkehren“ ändern.",
  mismatch: "Die Beträge passen nicht zu den Kontoständen in der Datei. Bitte Betrag und Kontostand prüfen.",
};

function Preview({ result: r }: { result: TableResult }) {
  const skipped = [
    r.pending && `${r.pending} vorgemerkt`,
    r.failed && `${r.failed} abgelehnt oder storniert`,
    r.ignored && `${r.ignored} ohne Datum und Betrag`,
  ].filter(Boolean);
  return (
    <div role="status" className="flex flex-col gap-2 border border-line-soft bg-head p-3 text-[13px]">
      <div className="font-semibold">
        {r.rows} Buchungen{r.date_from && ` vom ${formatDate(r.date_from)} bis ${formatDate(r.date_to)}`}
      </div>
      <div className="text-muted">
        Eingänge {formatMoney(r.incoming)} · Ausgänge {formatMoney(r.outgoing)}
        {skipped.length > 0 && ` · übersprungen: ${skipped.join(", ")}`}
      </div>
      {r.balance_check && (
        <div className={r.balance_check === "ok" ? "text-good-text" : "text-warn-text"}>{BALANCE[r.balance_check]}</div>
      )}
      {r.problems.length > 0 && (
        <div className="flex gap-2 text-warn-text">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <div className="font-semibold">Diese Zeilen kann AuVo nicht lesen, sie würden fehlen:</div>
            <ul className="m-0 pl-4 break-words">
              {r.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
              {r.more_problems > 0 && <li>und {r.more_problems} weitere</li>}
            </ul>
          </div>
        </div>
      )}
      <ul className="m-0 flex list-none flex-col p-0">
        {r.sample.map((s, i) => (
          <li key={i} className="flex flex-wrap items-baseline gap-x-3 border-t border-line-soft py-1">
            <span className="whitespace-nowrap">{formatDate(s.booking_date)}</span>
            <span className="min-w-0 flex-1 truncate">
              {s.counterparty_name || "ohne Namen"} <span className="text-muted">{s.remittance}</span>
            </span>
            <span className={`tabular-nums whitespace-nowrap ${Number(s.amount) < 0 ? "text-warn-text" : "text-good-text"}`}>
              {formatMoney(s.amount)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
