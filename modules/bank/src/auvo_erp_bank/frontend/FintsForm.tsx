import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, http, Input } from "@auvo/core";

import { type Account, useBankMutation } from "./api";

/** Bankleitzahl aus einer deutschen IBAN (Stellen 5 bis 12). */
export function blzOf(iban: string | null): string {
  const plain = (iban ?? "").replace(/\s/g, "").toUpperCase();
  return /^DE\d{20}$/.test(plain) ? plain.slice(4, 12) : "";
}

/** Zugang für den Abruf über FinTS (seit 0.63). Die PIN wird hier nicht abgefragt und nie gespeichert. */
export function FintsForm({ account, onDone }: { account: Account; onDone: () => void }) {
  const existing = account.fints ?? null;
  const [blz, setBlz] = useState(existing?.blz ?? blzOf(account.iban));
  const [url, setUrl] = useState(existing?.url ?? "");
  const [user, setUser] = useState("");
  const [customer, setCustomer] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const path = `/api/bank/accounts/${account.id}/fints`;
  const save = useBankMutation((body: unknown) => http.put<Account>(path, body));
  const remove = useBankMutation(() => http.del<Account>(path));

  async function run(action: () => Promise<unknown>) {
    setErrors({});
    setMessage(null);
    try {
      await action();
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() =>
      save.mutateAsync({ blz: blz.trim(), url: url.trim(), user: user.trim() || null, customer: customer.trim() || null }),
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div>
        <div className="font-semibold">{account.name}: Umsätze über FinTS abrufen</div>
        <div className="text-[12.5px] text-muted">
          Die Angaben stehen im Online-Banking oder auf der Hilfeseite der Bank unter „FinTS“ oder „HBCI mit PIN/TAN“. Die PIN
          gibst du erst beim Abruf ein, sie wird nicht gespeichert.
        </div>
      </div>
      <div className="grid items-start gap-3 md:grid-cols-[140px_1.6fr_1fr_1fr]">
        <Field label="Bankleitzahl" error={errors.blz}>
          {(id) => <Input id={id} value={blz} maxLength={8} inputMode="numeric" onChange={(e) => setBlz(e.target.value)} />}
        </Field>
        <Field label="FinTS-Adresse (URL)" error={errors.url}>
          {(id) => (
            <Input id={id} type="url" value={url} maxLength={200} placeholder="https://…" onChange={(e) => setUrl(e.target.value)} />
          )}
        </Field>
        <Field
          label="Benutzerkennung"
          error={errors.user}
          hint={existing ? "Leer lassen, um die gespeicherte zu behalten" : "Bei Volksbanken der VR-NetKey"}
        >
          {(id) => <Input id={id} value={user} maxLength={50} autoComplete="off" onChange={(e) => setUser(e.target.value)} />}
        </Field>
        <Field label="Kundennummer" error={errors.customer} hint="Nur wenn die Bank eine eigene verlangt">
          {(id) => <Input id={id} value={customer} maxLength={50} autoComplete="off" onChange={(e) => setCustomer(e.target.value)} />}
        </Field>
      </div>
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Speichern
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
        {existing && (
          <Button variant="danger" disabled={remove.isPending} onClick={() => void run(() => remove.mutateAsync(undefined))}>
            Zugang entfernen
          </Button>
        )}
      </div>
    </form>
  );
}
