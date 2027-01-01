import type { ComponentType, ReactNode } from "react";
import { Link } from "react-router";

import { useCan, useMe } from "../api/auth";
import { Card, CardTitle } from "./ui";

/** Seite eines Moduls hinter `ModuleGate` (für die Routen aus `modules.ts`). */
export function gatedPage(id: string, Page: ComponentType): ComponentType {
  return function GatedPage() {
    return (
      <ModuleGate id={id}>
        <Page />
      </ModuleGate>
    );
  };
}

/** Seite eines Moduls nur zeigen, wenn das Modul im Mandanten aktiv ist (die API antwortet sonst 404). */
export function ModuleGate({ id, children }: { id: string; children: ReactNode }) {
  const me = useMe();
  const canManage = useCan("system.modules.manage");
  if (me.isLoading) return <p className="text-muted">Lädt …</p>;
  if (me.data?.modules.includes(id)) return children;
  return (
    <Card>
      <CardTitle title="Modul nicht aktiv" sub={`Modul-ID ${id}`} />
      <p className="mb-0 text-muted">
        Dieses Modul ist in diesem Mandanten ausgeschaltet.{" "}
        {canManage ? (
          <>
            Einschalten unter <Link to="/system/module">System → Module</Link>.
          </>
        ) : (
          "Die Verwaltung kann es unter System → Module einschalten."
        )}
      </p>
    </Card>
  );
}
