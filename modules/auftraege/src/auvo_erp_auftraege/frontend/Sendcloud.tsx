// Verkauf → Versand → Sendcloud (seit 0.90): Konto verbinden, Versandarten übernehmen.
import { type FormEvent, useState } from "react";

import { ApiError, Badge, Button, Card, CardTitle, Checkbox, ErrorBox, Field, http, Input, Link, useDialog } from "@auvo/core";

import { type SendcloudAccount, type SendcloudOption, type ShippingMethod, useAuftraegeMutation, useSendcloudAccount, useSendcloudOptions } from "./api";

const URL = "/api/auftraege/sendcloud";
const errorText = (err: unknown) => {
  if (!(err instanceof ApiError)) throw err;
  return err.message;
};

export function Sendcloud() {
  const { data, error } = useSendcloudAccount();
  const [editing, setEditing] = useState(false);
  return (
    <div className="flex max-w-3xl flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Sendcloud</h1>
        <p className="mt-1 mb-0 text-muted">
          Mit einem Konto bei Sendcloud kaufst du Labels von DHL, DPD, GLS und anderen direkt am Auftrag. Ohne Konto trägst du
          Sendungen weiter von Hand ein.
        </p>
      </div>
      <ErrorBox message={error?.message} />
      {data?.connected && !editing && <Connected account={data} onReplace={() => setEditing(true)} />}
      {data && (!data.connected || editing) && <KeyForm connected={data.connected} onDone={() => setEditing(false)} />}
      {data?.connected && <Options />}
    </div>
  );
}

function Connected({ account, onReplace }: { account: SendcloudAccount; onReplace: () => void }) {
  const dialog = useDialog();
  const [message, setMessage] = useState<string | null>(null);
  const remove = useAuftraegeMutation(() => http.del(`${URL}/account`));
  async function disconnect() {
    const ok = await dialog.confirm({
      title: "Sendcloud trennen?",
      message: "Die Schlüssel werden hier gelöscht. Gekaufte Labels und Sendungen bleiben. Lösche die Schlüssel danach auch bei Sendcloud.",
      confirmLabel: "Trennen",
    });
    if (!ok) return;
    setMessage(null);
    try {
      await remove.mutateAsync(undefined);
    } catch (err) {
      setMessage(errorText(err));
    }
  }
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <CardTitle title="Verbindung" />
        <Badge tone="good">verbunden</Badge>
      </div>
      <p className="m-0 text-[13px] break-all text-muted">
        Öffentlicher Schlüssel <span className="font-mono">{account.public_key}</span>
      </p>
      <ErrorBox message={message} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={onReplace}>Schlüssel ersetzen</Button>
        <Button variant="ghost" disabled={remove.isPending} onClick={() => void disconnect()}>
          Trennen
        </Button>
      </div>
    </Card>
  );
}

function KeyForm({ connected, onDone }: { connected: boolean; onDone: () => void }) {
  const [keys, setKeys] = useState({ public_key: "", secret_key: "" });
  const [message, setMessage] = useState<string | null>(null);
  const save = useAuftraegeMutation((body: unknown) => http.put<SendcloudAccount>(`${URL}/account`, body));
  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    try {
      await save.mutateAsync({ public_key: keys.public_key.trim(), secret_key: keys.secret_key.trim() });
      setKeys({ public_key: "", secret_key: "" }); // der Schlüssel bleibt nicht im Browser stehen
      onDone();
    } catch (err) {
      setMessage(errorText(err));
    }
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title={connected ? "Schlüssel ersetzen" : "Konto verbinden"} />
      <ol className="m-0 flex list-decimal flex-col gap-1 pl-5 text-[13px]">
        <li>
          Bei Sendcloud <b>Einstellungen → Integrationen</b> öffnen und „Sendcloud API“ verbinden, Name „AuVo ERP“.
        </li>
        <li>Beide Schlüssel hier eintragen. Sendcloud zeigt den geheimen nur einmal.</li>
        <li>
          Vor dem ersten echten Paket: Vertrag zur Auftragsverarbeitung mit Sendcloud schließen und Sendcloud in der
          Datenschutzerklärung nennen. Name und Anschrift der Empfänger gehen dorthin.
        </li>
      </ol>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field label="Öffentlicher Schlüssel (Public Key)">
          {(id) => <Input id={id} autoComplete="off" value={keys.public_key} onChange={(e) => setKeys({ ...keys, public_key: e.target.value })} />}
        </Field>
        <Field label="Geheimer Schlüssel (Secret Key)" hint="wird verschlüsselt gespeichert und nicht mehr angezeigt">
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" value={keys.secret_key} onChange={(e) => setKeys({ ...keys, secret_key: e.target.value })} />
          )}
        </Field>
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={save.isPending || !keys.public_key.trim() || !keys.secret_key.trim()}>
            {save.isPending ? "Prüft …" : "Prüfen und speichern"}
          </Button>
          {connected && (
            <Button variant="ghost" onClick={onDone}>
              Abbrechen
            </Button>
          )}
        </div>
      </form>
    </Card>
  );
}

const keyOf = (o: SendcloudOption) => `${o.code}|${o.contract_id ?? ""}`;

function Options() {
  const { data, error, isLoading } = useSendcloudOptions(true);
  const [chosen, setChosen] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const add = useAuftraegeMutation((options: SendcloudOption[]) =>
    http.post<ShippingMethod[]>(`${URL}/options`, { options: options.map((o) => ({ code: o.code, contract_id: o.contract_id })) }),
  );
  async function submit() {
    setMessage(null);
    try {
      await add.mutateAsync((data ?? []).filter((o) => chosen.includes(keyOf(o))));
      setChosen([]);
    } catch (err) {
      setMessage(errorText(err));
    }
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Versandarten übernehmen" sub="Zur Auswahl steht, was im Sendcloud-Konto freigeschaltet ist (innerhalb Deutschlands)." />
      <ErrorBox message={message ?? error?.message} />
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {data?.length === 0 && <p className="m-0 text-muted">Im Konto ist keine Versandart freigeschaltet.</p>}
      <ul className="m-0 flex list-none flex-col p-0">
        {data?.map((o) => {
          const key = keyOf(o);
          const details = [
            o.carrier,
            o.max_weight && `bis ${Number(o.max_weight).toLocaleString("de-DE")} kg`,
            o.dimensions,
            o.contract_name && `Vertrag ${o.contract_name}`,
          ];
          return (
            <li key={key} className="border-t border-line-soft py-2">
              {o.added ? (
                <span>
                  {o.name} <span className="text-muted">· übernommen</span>
                </span>
              ) : (
                <Checkbox
                  label={o.name}
                  checked={chosen.includes(key)}
                  onChange={(e) => setChosen(e.target.checked ? [...chosen, key] : chosen.filter((x) => x !== key))}
                />
              )}
              <div className="text-[12.5px] text-muted">
                {details.filter(Boolean).join(" · ")}
                {o.test && " · Testlabel, kostet nichts und wird nicht befördert"}
              </div>
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={!chosen.length || add.isPending} onClick={() => void submit()}>
          Übernehmen
        </Button>
        <Link to="/auftraege/versandarten">Zu den Versandarten</Link>
      </div>
    </Card>
  );
}
