import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  http,
  Input,
  Select,
  useCan,
  useDialog,
} from "@auvo/core";

import {
  migratableRules,
  type Rule,
  type RulesMigrated,
  TAX_RATES,
  useBankMutation,
  useOptional,
  useRules,
} from "./api";
import { type LedgerAccount, LedgerAccountPicker } from "./LedgerAccountPicker";

const KIND_PREFIX: Record<Rule["kind"], string> = { iban: "Konto ", email: "PayPal ", text: "Text " };

/** Regeln für die Einordnung: Gegenkonto (IBAN), PayPal-Adresse (seit 0.5) oder Text, geschäftlich oder privat. */
export function Rules() {
  const canManage = useCan("bank.manage");
  const dialog = useDialog();
  const { konten } = useOptional();
  const rules = useRules();
  const [adding, setAdding] = useState(false);
  const remove = useBankMutation((id: string) => http.del(`/api/bank/rules/${id}`));

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Regeln</h1>
      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle
            title="Regeln"
            sub="Ordnen Buchungen ein. Konten von Kunden und Lieferanten stehen als Bankverbindung im Kundenstamm (AuVo lernt sie beim Zuordnen); eine private Regel gewinnt gegen alles außer einer erfassten Zahlung. Mit Konto wird eine Buchung ohne Beleg vorbelegt."
          />
          {canManage && !adding && <Button onClick={() => setAdding(true)}>Neue Regel</Button>}
        </div>
        {rules.isError && <ErrorBox message={rules.error.message} />}
        {rules.data && <MigrateHint rules={rules.data} />}
        {adding && <RuleForm konten={konten} onDone={() => setAdding(false)} />}
        {rules.data?.length === 0 && !adding && <p className="m-0 text-muted">Noch keine Regeln.</p>}
        {rules.data && rules.data.length > 0 && (
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="py-1.5 font-semibold">MUSTER</th>
                <th className="py-1.5 font-semibold">EINORDNUNG</th>
                <th className="py-1.5 font-semibold">KUNDE</th>
                {konten && <th className="py-1.5 font-semibold">KONTO</th>}
                <th className="py-1.5 font-semibold">NOTIZ</th>
                <th className="py-1.5 font-semibold">SEIT</th>
                <th className="py-1.5" aria-label="Aktionen" />
              </tr>
            </thead>
            <tbody>
              {rules.data.map((r: Rule) => (
                <tr key={r.id} className="border-t border-line-soft">
                  <td className="py-2">
                    <span className="text-muted">{KIND_PREFIX[r.kind]}</span>
                    {r.pattern}
                  </td>
                  <td className={`py-2 ${r.classification === "private" ? "text-warn-text" : ""}`}>
                    {r.classification === "private" ? "privat" : "geschäftlich"}
                  </td>
                  <td className="py-2 text-muted">{r.party_name ?? "–"}</td>
                  {konten && (
                    <td className="py-2 text-muted">
                      {r.account ? (
                        <>
                          <span className="font-mono">{r.account}</span> {r.account_label}
                          {r.tax_rate && Number(r.tax_rate) > 0 && ` (${Number(r.tax_rate)} %)`}
                        </>
                      ) : (
                        "–"
                      )}
                    </td>
                  )}
                  <td className="py-2 text-muted">{r.note ?? ""}</td>
                  <td className="py-2 text-muted">{formatDate(r.created_at)}</td>
                  <td className="py-2 text-right">
                    {canManage && (
                      <Button
                        variant="ghost"
                        disabled={remove.isPending}
                        onClick={async () => {
                          if (await dialog.confirm({ title: "Regel löschen?", confirmLabel: "Löschen", danger: true }))
                            remove.mutate(r.id);
                        }}
                      >
                        Löschen
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

/** Hinweis mit Knopf: alte IBAN-Regeln mit Kunde als Bankverbindung in den Kundenstamm übernehmen. */
function MigrateHint({ rules }: { rules: Rule[] }) {
  const canManage = useCan("bank.manage");
  const canParties = useCan("parties.write");
  const [result, setResult] = useState<RulesMigrated | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const migrate = useBankMutation(() => http.post<RulesMigrated>("/api/bank/rules/migrate", {}));
  const count = migratableRules(rules).length;

  async function run() {
    setMessage(null);
    try {
      setResult(await migrate.mutateAsync(undefined));
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  if (count === 0 && !result) return null;
  return (
    <div className="flex flex-col gap-2 border border-line-soft bg-head p-3" role="status">
      {count > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <p className="m-0 flex-1">
            {count === 1 ? "1 Regel mit Kunde kann" : `${count} Regeln mit Kunde können`} als Bankverbindung in den
            Kundenstamm übernommen werden. Danach erkennt AuVo die Kunden darüber, und die Regeln entfallen.
          </p>
          {canManage && canParties ? (
            <Button variant="primary" disabled={migrate.isPending} onClick={() => void run()}>
              Übernehmen
            </Button>
          ) : (
            <span className="text-[12.5px] text-muted">Dafür fehlt das Recht, Kunden zu bearbeiten.</span>
          )}
        </div>
      )}
      {result && (
        <p className="m-0 text-good-text">
          {result.moved === 1 ? "1 Bankverbindung übernommen." : `${result.moved} Bankverbindungen übernommen.`}
        </p>
      )}
      {result && result.failed.length > 0 && (
        <ul className="m-0 pl-5 text-warn-text">
          {result.failed.map(([iban, reason]) => (
            <li key={iban}>
              {iban}: {reason}
            </li>
          ))}
        </ul>
      )}
      <ErrorBox message={message} />
    </div>
  );
}

function RuleForm({ konten, onDone }: { konten: boolean; onDone: () => void }) {
  const [kind, setKind] = useState<Rule["kind"]>("text");
  const [pattern, setPattern] = useState("");
  const [classification, setClassification] = useState<Rule["classification"]>("business");
  const [note, setNote] = useState("");
  const [account, setAccount] = useState<LedgerAccount | null>(null);
  const [taxRate, setTaxRate] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useBankMutation((body: unknown) => http.post<Rule>("/api/bank/rules", body));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const withAccount = konten && classification === "business" && account;
      await save.mutateAsync({
        kind,
        pattern: pattern.trim(),
        classification,
        note: note.trim() || null,
        account: withAccount ? account.number : null,
        tax_rate: withAccount && taxRate ? taxRate : null,
      });
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="grid items-start gap-3 md:grid-cols-[180px_1fr_180px]">
        <Field label="Art" error={errors.kind}>
          {(id) => (
            <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as Rule["kind"])}>
              <option value="text">Text</option>
              <option value="iban">Gegenkonto (IBAN)</option>
              <option value="email">PayPal-Adresse</option>
            </Select>
          )}
        </Field>
        <Field
          label={kind === "iban" ? "IBAN" : kind === "email" ? "E-Mail" : "Text"}
          error={errors.pattern}
          hint={kind === "text" ? "Gesucht in Gegenseite, Verwendungszweck und Buchungstext" : undefined}
        >
          {(id) => <Input id={id} value={pattern} maxLength={140} onChange={(e) => setPattern(e.target.value)} />}
        </Field>
        <Field label="Einordnung" error={errors.classification}>
          {(id) => (
            <Select id={id} value={classification} onChange={(e) => setClassification(e.target.value as Rule["classification"])}>
              <option value="business">geschäftlich</option>
              <option value="private">privat</option>
            </Select>
          )}
        </Field>
      </div>
      {konten && classification === "business" && (
        <div className="grid items-start gap-3 md:grid-cols-[1fr_160px]">
          <Field label="Konto (optional)" hint="Für Buchungen ohne Beleg, z. B. Gebühren oder Versicherung" error={errors.account}>
            {() => <LedgerAccountPicker value={account} onChange={setAccount} name="Konto der Regel" />}
          </Field>
          <Field label="Steuer im Betrag" error={errors.tax_rate}>
            {(id) => (
              <Select id={id} value={taxRate} onChange={(e) => setTaxRate(e.target.value)} disabled={!account}>
                <option value="">ohne</option>
                {TAX_RATES.map((r) => (
                  <option key={r} value={r}>
                    {r} %
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      )}
      <Field label="Notiz" error={errors.note}>
        {(id) => <Input id={id} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Anlegen
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
