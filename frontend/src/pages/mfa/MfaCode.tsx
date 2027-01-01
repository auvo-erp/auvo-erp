import { type FormEvent, useState } from "react";
import { Navigate, useNavigate } from "react-router";

import { useQueryClient } from "@tanstack/react-query";

import { ME_KEY, useLogout, useMe, useVerifyMfa } from "../../api/auth";
import { ApiError } from "../../api/http";
import { Button, Field, Input } from "../../components/form";
import { AuthShell } from "../auth/AuthShell";

/** Zweiter Schritt der Anmeldung. */
export function MfaCode() {
  const me = useMe();
  const verify = useVerifyMfa();
  const logout = useLogout();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState(false);
  const err = verify.error instanceof ApiError ? verify.error : null;

  if (me.isLoading) return <AuthShell title="Lädt …">{null}</AuthShell>;
  if (!me.data) return <Navigate to="/anmelden" replace />;
  if (me.data.mfa.state !== "pending") return <Navigate to="/" replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await verify.mutateAsync(code);
      navigate("/", { replace: true });
    } catch (caught) {
      setCode("");
      // Zu viele falsche Codes: Sitzung ist beendet, zurück zur Anmeldung mit Hinweis
      if (caught instanceof ApiError && caught.status === 401) {
        navigate("/anmelden", { replace: true, state: { notice: caught.message } });
        qc.setQueryData(ME_KEY, null);
      }
    }
  }

  return (
    <AuthShell title="Bestätigungscode" sub={me.data.user.email}>
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field
          label={recovery ? "Wiederherstellungscode" : "Code aus der Authenticator-App"}
          hint={recovery ? "Jeder Code gilt einmal" : "6 Ziffern, ändert sich alle 30 Sekunden"}
          error={err?.fields.code ?? (err && !err.fields.code ? err.message : undefined)}
        >
          {(id) => (
            <Input
              id={id}
              key={recovery ? "r" : "t"}
              autoFocus
              autoComplete="one-time-code"
              inputMode={recovery ? "text" : "numeric"}
              maxLength={recovery ? 20 : 7}
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          )}
        </Field>
        <Button variant="primary" type="submit" disabled={verify.isPending || code.trim().length < 6}>
          {verify.isPending ? "Prüft …" : "Anmelden"}
        </Button>
        <div className="flex flex-wrap justify-between gap-2 text-[12.5px]">
          <button
            type="button"
            className="cursor-pointer border-0 bg-transparent p-0 text-blue underline"
            onClick={() => {
              setRecovery((r) => !r);
              setCode("");
            }}
          >
            {recovery ? "Code aus der App verwenden" : "Handy nicht zur Hand? Wiederherstellungscode"}
          </button>
          <button
            type="button"
            className="cursor-pointer border-0 bg-transparent p-0 text-muted underline"
            onClick={async () => {
              await logout.mutateAsync().catch(() => undefined);
              navigate("/anmelden", { replace: true });
            }}
          >
            Abbrechen
          </button>
        </div>
      </form>
    </AuthShell>
  );
}
