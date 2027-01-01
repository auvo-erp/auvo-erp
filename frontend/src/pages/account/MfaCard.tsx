import { useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, ShieldOff } from "lucide-react";
import { type FormEvent, useState } from "react";

import { type Me, ME_KEY, useDisableMfa, useNewRecoveryCodes } from "../../api/auth";
import { ApiError } from "../../api/http";
import { Button, Field, Input } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { MfaSetupFlow } from "../mfa/MfaSetupFlow";
import { RecoveryCodes } from "../mfa/RecoveryCodes";

type Mode = null | "setup" | "codes" | "disable";

export function MfaCard({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<Mode>(null);
  const { enabled, required, recovery_codes_left } = me.mfa;

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Zwei-Faktor-Anmeldung"
        sub={required ? "Für Administratoren Pflicht" : "Empfohlen: schützt auch bei gestohlenem Passwort"}
      />
      <div className="flex items-center gap-2">
        {enabled ? (
          <>
            <ShieldCheck size={18} className="text-good" aria-hidden="true" />
            <span className="font-semibold text-good-text">Eingerichtet</span>
            <span className="text-muted">· {recovery_codes_left} Wiederherstellungscodes übrig</span>
          </>
        ) : (
          <>
            <ShieldOff size={18} className="text-warn" aria-hidden="true" />
            <span className="font-semibold text-warn-text">Nicht eingerichtet</span>
          </>
        )}
      </div>
      {enabled && recovery_codes_left <= 3 && (
        <p className="m-0 text-warn-text">Nur noch wenige Wiederherstellungscodes: bitte neue erzeugen.</p>
      )}

      {mode === null && (
        <div className="flex flex-wrap gap-2">
          {!enabled && (
            <Button variant="primary" onClick={() => setMode("setup")}>
              Einrichten
            </Button>
          )}
          {enabled && (
            <Button variant="secondary" onClick={() => setMode("codes")}>
              Neue Wiederherstellungscodes
            </Button>
          )}
          {enabled && !required && (
            <Button variant="ghost" onClick={() => setMode("disable")}>
              Ausschalten
            </Button>
          )}
        </div>
      )}
      {mode === "setup" && (
        <MfaSetupFlow
          email={me.user.email}
          onDone={async () => {
            await qc.invalidateQueries({ queryKey: ME_KEY });
            setMode(null);
          }}
        />
      )}
      {mode === "codes" && <NewCodes email={me.user.email} onClose={() => setMode(null)} />}
      {mode === "disable" && <Disable email={me.user.email} onClose={() => setMode(null)} />}
    </Card>
  );
}

function NewCodes({ email, onClose }: { email: string; onClose: () => void }) {
  const renew = useNewRecoveryCodes();
  const [code, setCode] = useState("");
  const err = renew.error instanceof ApiError ? renew.error : null;

  if (renew.data) {
    return (
      <div className="flex flex-col gap-3">
        <RecoveryCodes codes={renew.data.codes} email={email} />
        <Button variant="primary" onClick={onClose}>
          Fertig
        </Button>
      </div>
    );
  }

  return (
    <form
      onSubmit={async (e: FormEvent) => {
        e.preventDefault();
        await renew.mutateAsync(code).catch(() => setCode(""));
      }}
      className="flex flex-col gap-3"
      noValidate
    >
      <Field label="Aktueller Code aus der App" hint="Die bisherigen Wiederherstellungscodes werden ungültig" error={err?.fields.code ?? err?.message}>
        {(id) => <Input id={id} inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} onChange={(e) => setCode(e.target.value)} />}
      </Field>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="primary" type="submit" disabled={renew.isPending || code.trim().length < 6}>
          Neue Codes erzeugen
        </Button>
      </div>
    </form>
  );
}

function Disable({ email, onClose }: { email: string; onClose: () => void }) {
  const disable = useDisableMfa();
  const [password, setPassword] = useState("");
  const err = disable.error instanceof ApiError ? disable.error : null;
  return (
    <form
      onSubmit={async (e: FormEvent) => {
        e.preventDefault();
        try {
          await disable.mutateAsync(password);
          onClose();
        } catch {
          setPassword("");
        }
      }}
      className="flex flex-col gap-3"
      noValidate
    >
      <input type="text" autoComplete="username" value={email} readOnly hidden />
      <Field label="Passwort zur Bestätigung" error={err?.fields.password ?? (err && !err.fields.password ? err.message : undefined)}>
        {(id) => <Input id={id} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
      </Field>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="danger" type="submit" disabled={disable.isPending || !password}>
          Zwei-Faktor ausschalten
        </Button>
      </div>
    </form>
  );
}
