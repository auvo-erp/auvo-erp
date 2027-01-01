import { useLocation } from "react-router";

import { useMenu, useModules } from "../api/client";
import { Card, CardTitle, StatusPill } from "../components/ui";

// Seite für Module ohne eigene Oberfläche (oder deren Frontend nicht eingespielt ist).
export function ModulePage() {
  const { pathname } = useLocation();
  const menu = useMenu();
  const modules = useModules();

  const entry = menu.data?.find((m) => pathname === m.path || pathname.startsWith(`${m.path}/`));
  const mod = entry ? modules.data?.find((m) => m.id === entry.module) : undefined;

  if (menu.isLoading) return <p className="text-muted">Lädt …</p>;

  if (!entry) {
    return (
      <Card>
        <CardTitle title="Seite nicht gefunden" sub={pathname} />
        <p className="mb-0 text-muted">Diese Adresse gehört zu keinem aktiven Modul.</p>
      </Card>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <h1 className="m-0 text-xl font-semibold tracking-tight">{entry.label}</h1>
        {mod && <StatusPill status={mod.status} />}
      </div>
      <Card>
        <CardTitle title={mod?.name ?? entry.module} sub={`Modul-ID ${entry.module} · Version ${mod?.version ?? "?"}`} />
        <p className="mb-0 text-muted">
          Die API dieses Moduls ist aktiv unter <code className="text-text">/api/{entry.module}/</code>. Eine eigene
          Oberfläche bringt es nicht mit, oder sie wurde noch nicht eingespielt (
          <code className="text-text">auvo-erp modules frontend</code>, danach neu bauen).
        </p>
      </Card>
    </div>
  );
}
