import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useEffect } from "react";
import { Navigate, useLocation } from "react-router";

import { ME_KEY, useMe } from "../api/auth";
import { UNAUTHORIZED_EVENT } from "../api/http";
import { ErrorBox } from "./form";

/** Zeigt den Inhalt nur angemeldeten Benutzern, sonst geht es zur Anmeldung. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const qc = useQueryClient();
  const location = useLocation();

  // Meldet die API irgendwo „nicht angemeldet“, gilt die Sitzung als beendet
  useEffect(() => {
    const onUnauthorized = () => {
      // Nicht qc.clear(): läuft die Abfrage „angemeldet?“ gerade, hinge sie danach für immer
      // (Beobachter an einer entfernten Abfrage, Anzeige bliebe bei „Lädt …“)
      qc.setQueryData(ME_KEY, null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [qc]);

  if (me.isLoading) return <p className="p-6 text-muted">Lädt …</p>;
  if (me.isError) {
    return (
      <div className="p-6">
        <ErrorBox message={`Server nicht erreichbar: ${me.error.message}`} />
      </div>
    );
  }
  if (!me.data) {
    const from = location.pathname + location.search;
    return <Navigate to="/anmelden" replace state={{ from }} />;
  }
  // Passwort stimmt, zweiter Faktor fehlt noch bzw. muss eingerichtet werden
  if (me.data.mfa.state === "pending") return <Navigate to="/anmelden/code" replace />;
  if (me.data.mfa.state === "setup") return <Navigate to="/zwei-faktor-einrichten" replace />;
  return <>{children}</>;
}
