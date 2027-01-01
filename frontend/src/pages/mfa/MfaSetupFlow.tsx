import { type FormEvent, useEffect, useRef, useState } from "react";

import { type MfaSetup, useMfaConfirm, useMfaSetup } from "../../api/auth";
import { ApiError } from "../../api/http";
import { Button, ErrorBox, Field, Input } from "../../components/form";
import { RecoveryCodes } from "./RecoveryCodes";

/** Zwei-Faktor einrichten: QR-Code scannen, ersten Code bestätigen, Codes sichern. */
export function MfaSetupFlow({ email, onDone }: { email: string; onDone: () => void }) {
  const start = useMfaSetup();
  const confirm = useMfaConfirm();
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [showSecret, setShowSecret] = useState(false);
  const started = useRef(false);
  const err = confirm.error instanceof ApiError ? confirm.error : null;

  useEffect(() => {
    // StrictMode ruft Effekte doppelt auf: nur einmal ein Geheimnis erzeugen
    if (started.current) return;
    started.current = true;
    start.mutateAsync().then(setSetup, () => undefined);
  }, [start]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      setCodes((await confirm.mutateAsync(code)).codes);
    } catch {
      setCode("");
    }
  }

  if (codes) {
    return (
      <div className="flex flex-col gap-4">
        <p role="status" className="m-0 text-good-text">
          Zwei-Faktor-Anmeldung ist eingerichtet. Andere Geräte wurden abgemeldet.
        </p>
        <RecoveryCodes codes={codes} email={email} />
        <Button variant="primary" onClick={onDone}>
          Ich habe die Codes gesichert
        </Button>
      </div>
    );
  }

  if (start.isError) return <ErrorBox message={start.error.message} />;
  if (!setup) return <p className="m-0 text-muted">Lädt …</p>;

  const grouped = setup.secret.match(/.{1,4}/g)?.join(" ") ?? setup.secret;
  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <ol className="m-0 flex flex-col gap-2 pl-5">
        <li>
          Eine Authenticator-App öffnen (z. B. Aegis, 2FAS, Google oder Microsoft Authenticator, Passwort-Manager).
        </li>
        <li>Diesen QR-Code scannen:</li>
      </ol>
      <img
        src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(setup.qr_svg)}`}
        alt="QR-Code zum Einrichten der Authenticator-App"
        className="size-[200px] self-center bg-white"
      />
      <div className="text-center text-[12.5px]">
        {showSecret ? (
          <span>
            Schlüssel zum Abtippen: <code className="font-mono text-[13px] text-text">{grouped}</code>
          </span>
        ) : (
          <button type="button" className="cursor-pointer border-0 bg-transparent p-0 text-blue underline" onClick={() => setShowSecret(true)}>
            QR-Code lässt sich nicht scannen?
          </button>
        )}
      </div>
      <Field label="3. Code aus der App eingeben" error={err?.fields.code ?? (err && !err.fields.code ? err.message : undefined)}>
        {(id) => (
          <Input
            id={id}
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={7}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        )}
      </Field>
      <Button variant="primary" type="submit" disabled={confirm.isPending || code.replace(/\s/g, "").length !== 6}>
        Bestätigen
      </Button>
    </form>
  );
}
