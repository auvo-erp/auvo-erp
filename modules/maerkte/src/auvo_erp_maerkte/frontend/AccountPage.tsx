import { type FormEvent, useState } from "react";

import { Badge, Button, Card, CardTitle, ErrorBox, Field, Input, useDialog } from "@auvo/core";

import { type Account, deleteAccount, errorText, saveAccount, testAccount, useAccount, useMarketMutation } from "./api";
import { Hint } from "./Hint";

export const SCOPES: { scope: string; use: string }[] = [
  { scope: "READ:PURCHASE", use: "Verkäufe holen" },
  { scope: "READ:FINANCE", use: "Gebühren und Auszahlungen holen" },
  { scope: "READ:PRODUCT", use: "Produkte der App lesen" },
  { scope: "WRITE:PRODUCT", use: "Artikel und Preise in die App übertragen" },
];

/** Zugang zu PayPal POS: Schlüssel hinterlegen, prüfen, trennen. */
export function AccountPage() {
  const { data, error } = useAccount();
  const dialog = useDialog();
  const [form, setForm] = useState({ client_id: "", key: "" });
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [result, setResult] = useState<Account | null>(null);
  const save = useMarketMutation(saveAccount);
  const test = useMarketMutation(testAccount);
  const remove = useMarketMutation(deleteAccount);
  const busy = save.isPending || test.isPending || remove.isPending;

  async function run(action: () => Promise<Account>) {
    setMessage(null);
    setResult(null);
    try {
      setResult(await action());
      return true;
    } catch (err) {
      setMessage(errorText(err));
      return false;
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const done = await run(() => save.mutateAsync({ client_id: form.client_id.trim(), key: form.key.trim() }));
    if (!done) return;
    setForm({ client_id: "", key: "" }); // der Schlüssel bleibt nicht im Browser stehen
    setEditing(false);
  }

  async function disconnect() {
    const ok = await dialog.confirm({
      title: "PayPal POS trennen?",
      message: "Der Schlüssel wird hier gelöscht. Märkte und übernommene Verkäufe bleiben. Lösche den Schlüssel danach auch in PayPal POS.",
      confirmLabel: "Trennen",
    });
    if (!ok) return;
    setResult(null);
    setMessage(null);
    try {
      await remove.mutateAsync(undefined);
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  const connected = !!data?.connected;
  return (
    <div className="flex max-w-3xl flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">PayPal POS verbinden</h1>
      <ErrorBox message={message ?? error?.message} />
      {result?.missing?.length === 0 && <Hint tone="good">Die Verbindung funktioniert.</Hint>}
      {!!result?.missing?.length && (
        <Hint tone="warn">
          Angemeldet, aber dem Schlüssel fehlt: {result.missing.join(", ")}. Erstelle in PayPal POS einen neuen mit allen Rechten.
        </Hint>
      )}

      {data && connected && !editing && (
        <Card className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <CardTitle title="Verbindung" />
            <Badge tone="good">verbunden</Badge>
          </div>
          <p className="m-0 text-[13px] text-muted">
            Client-ID <span className="font-mono">{data.client_id}</span>
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={busy} onClick={() => void run(() => test.mutateAsync(undefined))}>
              {test.isPending ? "Prüft …" : "Verbindung testen"}
            </Button>
            <Button disabled={busy} onClick={() => setEditing(true)}>
              Schlüssel ersetzen
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => void disconnect()}>
              Trennen
            </Button>
          </div>
        </Card>
      )}

      {data && (!connected || editing) && (
        <Card className="flex flex-col gap-3">
          <CardTitle title={connected ? "Schlüssel ersetzen" : "Schlüssel eintragen"} />
          <ol className="m-0 flex list-decimal flex-col gap-1 pl-5 text-[13px]">
            <li>
              Auf <span className="font-mono">my.zettle.com</span> anmelden und <b>Integrationen → API-Schlüssel</b> öffnen.
            </li>
            <li>
              Einen Schlüssel „AuVo ERP“ mit diesen Rechten erstellen:
              <ul className="m-0 list-none p-0">
                {SCOPES.map((s) => (
                  <li key={s.scope}>
                    <span className="font-mono">{s.scope}</span> <span className="text-muted">({s.use})</span>
                  </li>
                ))}
              </ul>
            </li>
            <li>Client-ID und Schlüssel hier eintragen. PayPal zeigt den Schlüssel nur einmal.</li>
          </ol>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <Field label="Client-ID">
              {(id) => <Input id={id} autoComplete="off" value={form.client_id} onChange={(e) => setForm({ ...form, client_id: e.target.value })} />}
            </Field>
            <Field label="API-Schlüssel" hint="wird verschlüsselt gespeichert und nicht mehr angezeigt">
              {(id) => (
                <Input id={id} type="password" autoComplete="new-password" value={form.key} onChange={(e) => setForm({ ...form, key: e.target.value })} />
              )}
            </Field>
            <div className="flex gap-2">
              <Button type="submit" variant="primary" disabled={busy || !form.client_id.trim() || !form.key.trim()}>
                {save.isPending ? "Prüft …" : "Prüfen und speichern"}
              </Button>
              {editing && (
                <Button variant="ghost" onClick={() => setEditing(false)}>
                  Abbrechen
                </Button>
              )}
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
