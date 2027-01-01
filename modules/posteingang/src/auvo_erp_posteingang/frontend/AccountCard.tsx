import { useEffect, useState, type FormEvent } from "react";

import {
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  Input,
  Select,
  Textarea,
  useMe,
} from "@auvo/core";

import { useAccount, useFetchAccount, useSaveAccount, useTestAccount } from "./api";

/** Postfach-Zugangsdaten des eigenen Benutzers (Karte auf „Mein Konto“, seit 0.46). */
export function AccountCard() {
  const me = useMe().data;
  const account = useAccount();
  const save = useSaveAccount();
  const test = useTestAccount();
  const fetchNow = useFetchAccount();
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [protocol, setProtocol] = useState("auto");
  const [host, setHost] = useState("");
  const [imapPort, setImapPort] = useState("993");
  const [smtpPort, setSmtpPort] = useState("587");
  const [password, setPassword] = useState("");
  const [signature, setSignature] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [loadedFor, setLoadedFor] = useState<string | null>(null);

  const data = account.data;
  useEffect(() => {
    if (data && loadedFor !== data.email_address) {
      setLoadedFor(data.email_address ?? "");
      setEmail(data.email_address ?? me?.user.email ?? "");
      setUsername(data.username ?? me?.user.email ?? "");
      setProtocol(data.protocol);
      setHost(data.host ?? "");
      setImapPort(String(data.imap_port));
      setSmtpPort(String(data.smtp_port));
      setEnabled(data.enabled);
      setSignature(data.signature ?? "");
    }
  }, [data, loadedFor, me]);

  // Neuer Server: Das gespeicherte Passwort ginge sonst dorthin
  const moved =
    !!data?.has_password &&
    (host.trim() !== data.host || Number(imapPort) !== data.imap_port || Number(smtpPort) !== data.smtp_port);

  if (!me) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await save.mutateAsync({
      email_address: email,
      username,
      protocol,
      host,
      imap_port: Number(imapPort),
      smtp_port: Number(smtpPort),
      password: password || null,
      signature: signature || null,
      enabled,
    });
    setPassword("");
  };

  const err = save.error ?? test.error ?? fetchNow.error;

  return (
    <Card>
      <CardTitle
        title="E-Mail-Postfach"
        sub="JMAP (z. B. Stalwart) oder IMAP — Zugang nur für dich, das Passwort wird nie angezeigt"
      />
      <form onSubmit={submit} className="mt-3 flex flex-col gap-3" noValidate>
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="E-Mail-Adresse (Absender)">
            {(id) => <Input id={id} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />}
          </Field>
          <Field label="Benutzername am Server">
            {(id) => <Input id={id} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />}
          </Field>
          <Field label="Server" hint="Bei Stalwart meist mail.deine-domain.de">
            {(id) => <Input id={id} value={host} onChange={(e) => setHost(e.target.value)} required />}
          </Field>
          <Field label="Protokoll">
            {(id) => (
              <Select id={id} value={protocol} onChange={(e) => setProtocol(e.target.value)}>
                <option value="auto">Automatisch (JMAP, sonst IMAP)</option>
                <option value="jmap">JMAP</option>
                <option value="imap">IMAP</option>
              </Select>
            )}
          </Field>
          <Field label="IMAP-Port">
            {(id) => <Input id={id} inputMode="numeric" value={imapPort} onChange={(e) => setImapPort(e.target.value)} />}
          </Field>
          <Field label="SMTP-Port (Senden)" hint="587 mit TLS oder 465">
            {(id) => <Input id={id} inputMode="numeric" value={smtpPort} onChange={(e) => setSmtpPort(e.target.value)} />}
          </Field>
        </div>
        <Field
          label={moved ? "Passwort (nötig, weil der Server geändert ist)" : data?.has_password ? "Neues Passwort (leer = behalten)" : "Passwort / App-Passwort"}
          hint="In Stalwart unter Account → Credentials → App Passwords erzeugen"
        >
          {(id) => (
            <Input
              id={id}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Field label="Signatur" hint="Wird an jede Mail aus deinem Postfach angehängt (mit „-- “ davor)">
          {(id) => <Textarea id={id} rows={4} value={signature} onChange={(e) => setSignature(e.target.value)} placeholder={"Mit freundlichen Grüßen\nDein Name\nFirma · Telefon"} />}
        </Field>
        <Checkbox label="Postfach regelmäßig abholen (alle 5 Minuten im Hintergrund)" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        <ErrorBox message={err ? err.message : null} />
        {save.isSuccess && !err && (
          <p role="status" className="m-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">
            Gespeichert.
          </p>
        )}
        {test.isSuccess && (
          <p role="status" className="m-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">
            Verbindung über {test.data.protocol === "jmap" ? "JMAP" : "IMAP"} steht, {test.data.mailboxes} Ordner gefunden.
          </p>
        )}
        {data?.last_sync_at && (
          <p className="m-0 text-sm text-muted">
            Zuletzt abgeholt: {new Date(data.last_sync_at).toLocaleString("de-DE")}
            {data.last_error ? ` — Fehler: ${data.last_error}` : ""}
          </p>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" onClick={() => test.mutate()} disabled={test.isPending}>
            Verbindung testen
          </Button>
          <Button type="button" onClick={() => fetchNow.mutate()} disabled={fetchNow.isPending || !data?.configured}>
            Jetzt abholen
          </Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>
            Speichern
          </Button>
        </div>
      </form>
    </Card>
  );
}
