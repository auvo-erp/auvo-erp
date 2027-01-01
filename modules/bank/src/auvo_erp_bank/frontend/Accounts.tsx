import { Landmark, Pencil } from "lucide-react";
import { type FormEvent, useState } from "react";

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
  Select,
  useCan,
} from "@auvo/core";

import { type Account, useAccounts, useBankMutation } from "./api";
import { FintsForm } from "./FintsForm";

const KIND_LABEL: Record<Account["kind"], string> = { bank: "Bankkonto", paypal: "PayPal", card: "Karte" };

/** Bankkonten (Auszüge über die IBAN zugeordnet), PayPal-Konten (seit 0.5) und Karten (seit 0.44); seit 0.44
 * bearbeitbar. */
export function Accounts() {
  const canManage = useCan("bank.manage");
  const [archived, setArchived] = useState(false);
  const accounts = useAccounts(archived);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [fints, setFints] = useState<string | null>(null);
  const toggle = useBankMutation((a: Account) => http.patch<Account>(`/api/bank/accounts/${a.id}`, { archived: !a.archived }));
  const business = useBankMutation((a: Account) =>
    http.patch<Account>(`/api/bank/accounts/${a.id}`, { business_only: !a.business_only }),
  );

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Konten</h1>
      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle
            title="Konten"
            sub="Ein Kontoauszug wird über die IBAN seinem Konto zugeordnet, eine PayPal-CSV dem PayPal-Konto, eine C24-CSV der Karte mit dieser Kontonummer; bei anderen Umsatzlisten wählst du das Konto. Auf rein geschäftlichen Konten wird nichts als privat ausgeblendet."
          />
          <div className="flex items-center gap-3">
            <Checkbox label="Archivierte anzeigen" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
            {canManage && !adding && <Button onClick={() => setAdding(true)}>Neues Konto</Button>}
          </div>
        </div>
        {accounts.isError && <ErrorBox message={accounts.error.message} />}
        {adding && <AccountForm onDone={() => setAdding(false)} />}
        {accounts.data?.length === 0 && !adding && <p className="m-0 text-muted">Noch kein Konto angelegt.</p>}
        {accounts.data && accounts.data.length > 0 && (
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="py-1.5 font-semibold">NAME</th>
                <th className="py-1.5 font-semibold">ART · IBAN / E-MAIL</th>
                <th className="py-1.5 font-semibold">REIN GESCHÄFTLICH</th>
                <th className="py-1.5 text-right font-semibold">KONTOSTAND</th>
                <th className="py-1.5 font-semibold">LETZTER AUSZUG</th>
                <th className="py-1.5 text-right font-semibold">OFFEN</th>
                <th className="py-1.5" aria-label="Aktionen" />
              </tr>
            </thead>
            <tbody>
              {accounts.data.map((a) =>
                fints === a.id ? (
                  <tr key={a.id} className="border-t border-line-soft">
                    <td colSpan={7} className="py-2">
                      <FintsForm account={a} onDone={() => setFints(null)} />
                    </td>
                  </tr>
                ) : editing === a.id ? (
                  <tr key={a.id} className="border-t border-line-soft">
                    <td colSpan={7} className="py-2">
                      <AccountForm account={a} onDone={() => setEditing(null)} />
                    </td>
                  </tr>
                ) : (
                <tr key={a.id} className="border-t border-line-soft">
                  <td className="py-2 font-semibold">
                    {a.name}
                    {a.archived && <span className="font-normal text-warn-text"> · archiviert</span>}
                  </td>
                  <td className="py-2 text-muted">
                    {KIND_LABEL[a.kind]} · {a.kind === "paypal" ? a.email : (a.iban ?? "ohne IBAN")}
                    {a.bic && ` · ${a.bic}`}
                    {a.fints && " · FinTS"}
                  </td>
                  <td className="py-2">
                    {canManage ? (
                      <Checkbox
                        label={a.business_only ? "ja" : "nein"}
                        aria-label={`${a.name}: rein geschäftlich`}
                        checked={a.business_only}
                        disabled={business.isPending}
                        onChange={() => business.mutate(a)}
                      />
                    ) : a.business_only ? (
                      "ja"
                    ) : (
                      "nein"
                    )}
                  </td>
                  <td className="py-2 text-right tabular-nums">
                    {a.balance !== null ? `${formatMoney(a.balance)} am ${formatDate(a.balance_date)}` : "–"}
                  </td>
                  <td className="py-2 text-muted">{a.last_import_at ? formatDate(a.last_import_at) : "–"}</td>
                  <td className="py-2 text-right tabular-nums">{a.open_count}</td>
                  <td className="py-2 text-right">
                    {canManage && (
                      <span className="inline-flex items-center gap-1">
                        {a.kind === "bank" && !a.archived && (
                          <IconButton label={`${a.name}: Abruf über FinTS einrichten`} onClick={() => setFints(a.id)}>
                            <Landmark size={14} aria-hidden="true" />
                          </IconButton>
                        )}
                        <IconButton label={`${a.name} bearbeiten`} onClick={() => setEditing(a.id)}>
                          <Pencil size={14} aria-hidden="true" />
                        </IconButton>
                        <Button variant="ghost" onClick={() => toggle.mutate(a)} disabled={toggle.isPending}>
                          {a.archived ? "Wiederherstellen" : "Archivieren"}
                        </Button>
                      </span>
                    )}
                  </td>
                </tr>
                ),
              )}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

const DEFAULT_NAME: Record<Account["kind"], string> = { bank: "Geschäftskonto", paypal: "PayPal", card: "Karte" };

/** Konto anlegen oder (mit `account`, seit 0.44) bearbeiten. Die IBAN bleibt nach dem ersten Einlesen fest, die Art
 * wechselt nur zwischen Bankkonto und Karte. */
function AccountForm({ account, onDone }: { account?: Account; onDone: () => void }) {
  const [kind, setKind] = useState<Account["kind"]>(account?.kind ?? "bank");
  const [name, setName] = useState(account?.name ?? "Geschäftskonto");
  const [iban, setIban] = useState(account?.iban ?? "");
  const [email, setEmail] = useState(account?.email ?? "");
  const [bic, setBic] = useState(account?.bic ?? "");
  const [businessOnly, setBusinessOnly] = useState(account?.business_only ?? false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useBankMutation((body: unknown) =>
    account ? http.patch<Account>(`/api/bank/accounts/${account.id}`, body) : http.post<Account>("/api/bank/accounts", body),
  );
  const ibanFixed = !!account?.last_import_at && !!account.iban;
  const kinds: Account["kind"][] = !account ? ["bank", "card", "paypal"] : account.kind === "paypal" ? ["paypal"] : ["bank", "card"];

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const ident =
        kind === "paypal"
          ? { email: email.trim() }
          : { ...(ibanFixed ? {} : { iban: iban.trim() }), bic: bic.trim() || null };
      await save.mutateAsync({ name: name.trim(), kind, ...ident, business_only: businessOnly });
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="grid items-start gap-3 md:grid-cols-[140px_1fr_1.4fr_140px]">
        <Field label="Art" error={errors.kind}>
          {(id) => (
            <Select
              id={id}
              value={kind}
              disabled={kinds.length === 1}
              onChange={(e) => {
                const next = e.target.value as Account["kind"];
                setKind(next);
                if (!account && Object.values(DEFAULT_NAME).includes(name)) setName(DEFAULT_NAME[next]);
              }}
            >
              {kinds.map((k) => (
                <option key={k} value={k}>
                  {KIND_LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Name" error={errors.name}>
          {(id) => <Input id={id} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
        </Field>
        {kind !== "paypal" ? (
          <>
            <Field
              label="IBAN"
              error={errors.iban}
              hint={
                ibanFixed
                  ? "Nach dem ersten Einlesen nicht mehr änderbar"
                  : kind === "card"
                    ? "Leer lassen, wenn die Karte keine eigene hat"
                    : undefined
              }
            >
              {(id) => (
                <Input
                  id={id}
                  value={iban}
                  maxLength={42}
                  disabled={ibanFixed}
                  onChange={(e) => setIban(e.target.value)}
                />
              )}
            </Field>
            <Field label="BIC" error={errors.bic}>
              {(id) => <Input id={id} value={bic} maxLength={11} onChange={(e) => setBic(e.target.value)} />}
            </Field>
          </>
        ) : (
          <Field label="E-Mail des PayPal-Kontos" error={errors.email}>
            {(id) => <Input id={id} type="email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />}
          </Field>
        )}
      </div>
      <Checkbox
        label="Rein geschäftlich: alle Buchungen einlesen, nichts als privat ausblenden"
        checked={businessOnly}
        onChange={(e) => setBusinessOnly(e.target.checked)}
      />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          {account ? "Speichern" : "Anlegen"}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
