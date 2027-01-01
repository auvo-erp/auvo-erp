import { type FormEvent, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router";

import { useActivate, useActivationInfo } from "../../api/auth";
import { ApiError } from "../../api/http";
import { Button, ErrorBox, Field, Input } from "../../components/form";
import { AuthShell } from "./AuthShell";

/** Ältere Links mit dem Token im Pfad (/aktivieren/<token>) auf das Fragment umleiten. */
export function ActivationLegacy() {
  const { token = "" } = useParams();
  return <Navigate to={`/aktivieren#${token}`} replace />;
}

/** Einladung annehmen oder neues Passwort über einen Einmal-Link festlegen.
 *  Das Token steht im Fragment (/aktivieren#…), der Browser sendet es nie an den Server. */
export function Activation() {
  const token = useLocation().hash.slice(1);
  const info = useActivationInfo(token);
  const activate = useActivate(token);
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const err = activate.error instanceof ApiError ? activate.error : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== repeat) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    try {
      const r = await activate.mutateAsync(password);
      // Weiter zur Übersicht; ggf. leitet RequireAuth zur Code-Eingabe oder Einrichtung
      if (r) navigate("/", { replace: true });
    } catch {
      /* angezeigt über err */
    }
  }

  if (info.isLoading && token) return <AuthShell title="Lädt …">{null}</AuthShell>;
  if (!token || info.isError || !info.data) {
    return (
      <AuthShell title="Link ungültig">
        <p className="mt-0 text-muted">
          Dieser Link ist abgelaufen oder wurde schon benutzt. Bitte die Verwaltung um einen neuen Link.
        </p>
        <Link to="/anmelden" className="text-blue">
          Zur Anmeldung
        </Link>
      </AuthShell>
    );
  }

  const invite = info.data.purpose === "activation";
  return (
    <AuthShell
      title={invite ? "Zugang einrichten" : "Neues Passwort festlegen"}
      sub={
        <>
          {info.data.display_name} · {info.data.email}
        </>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <ErrorBox message={err && !err.fields.password ? err.message : null} />
        <Field label="Neues Passwort" hint="Mindestens 12 Zeichen. Ein Satz aus mehreren Wörtern ist gut merkbar." error={err?.fields.password}>
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
        </Field>
        <Field label="Passwort wiederholen" error={mismatch ? "Die Passwörter stimmen nicht überein" : undefined}>
          {(id) => (
            <Input id={id} type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />
          )}
        </Field>
        <Button variant="primary" type="submit" disabled={activate.isPending || !password}>
          {activate.isPending ? "Speichert …" : invite ? "Zugang einrichten" : "Passwort speichern"}
        </Button>
      </form>
    </AuthShell>
  );
}
