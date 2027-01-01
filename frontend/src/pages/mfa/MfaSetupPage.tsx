import { useQueryClient } from "@tanstack/react-query";
import { Navigate, useNavigate } from "react-router";

import { ME_KEY, useLogout, useMe } from "../../api/auth";
import { AuthShell } from "../auth/AuthShell";
import { MfaSetupFlow } from "./MfaSetupFlow";

/** Pflicht-Einrichtung für Administratoren nach der Anmeldung. */
export function MfaSetupPage() {
  const me = useMe();
  const qc = useQueryClient();
  const logout = useLogout();
  const navigate = useNavigate();

  if (me.isLoading) return <AuthShell title="Lädt …">{null}</AuthShell>;
  if (!me.data) return <Navigate to="/anmelden" replace />;
  if (me.data.mfa.state === "pending") return <Navigate to="/anmelden/code" replace />;
  if (me.data.mfa.state === "ok" && me.data.mfa.enabled) return <Navigate to="/" replace />;

  return (
    <AuthShell
      title="Zwei-Faktor-Anmeldung einrichten"
      sub="Für Administratoren Pflicht: Neben dem Passwort fragt AuVo ERP dann einen Code vom Handy ab."
    >
      <MfaSetupFlow
        email={me.data.user.email}
        onDone={async () => {
          await qc.invalidateQueries({ queryKey: ME_KEY });
          navigate("/", { replace: true });
        }}
      />
      <button
        type="button"
        className="mt-4 cursor-pointer border-0 bg-transparent p-0 text-[12.5px] text-muted underline"
        onClick={async () => {
          await logout.mutateAsync().catch(() => undefined);
          navigate("/anmelden", { replace: true });
        }}
      >
        Abmelden
      </button>
    </AuthShell>
  );
}
