import { Settings } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { useCan } from "../api/auth";
import { ApiError, type ModuleInfo, useModuleChange, useModules } from "../api/client";
import { useDialog } from "../components/dialog";
import { ErrorBox } from "../components/form";
import { Card, CardTitle, StatusPill } from "../components/ui";

export function Modules() {
  const { data, isLoading, isError, error } = useModules();
  const canManage = useCan("system.modules.manage");
  const change = useModuleChange();
  const [problem, setProblem] = useState<string | null>(null);

  const names = new Map((data ?? []).map((m) => [m.id, m.name ?? m.id]));
  const nameList = (ids: string[]) => (ids.length ? ids.map((id) => names.get(id) ?? id).join(", ") : "–");
  const sorted = (data ?? []).toSorted((a, b) => (a.name ?? a.id).localeCompare(b.name ?? b.id, "de"));

  const dialog = useDialog();

  async function toggle(m: ModuleInfo, active: boolean) {
    setProblem(null);
    try {
      let result = await change.mutateAsync({ id: m.id, active, confirm: false });
      if (!result.applied) {
        const verb = active ? "aktiviert" : "deaktiviert";
        const others = result.also.map((a) => a.name).join(", ");
        const why = active ? "benötigt" : "hängen davon ab";
        const question = active
          ? `„${m.name}“ ${why}: ${others}. Diese Module werden mit ${verb}.`
          : `Von „${m.name}“ ${why}: ${others}. Diese Module werden mit ${verb}, ihre Daten bleiben erhalten.`;
        const ok = await dialog.confirm({
          title: active ? "Module mit aktivieren?" : "Module mit deaktivieren?",
          message: question,
          confirmLabel: active ? "Alle aktivieren" : "Alle deaktivieren",
          danger: !active,
        });
        if (!ok) return;
        result = await change.mutateAsync({ id: m.id, active, confirm: true });
      }
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setProblem(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Module</h1>
        <p className="mt-1 mb-0 text-muted">
          Installierte Module für diesen Mandanten ein- und ausschalten. Ausgeschaltete Module verschwinden aus Menü und
          Rechten, ihre Daten bleiben erhalten.
        </p>
      </div>

      <ErrorBox message={problem} />

      <Card className="overflow-x-auto">
        <CardTitle title="Installierte Module" />
        {isLoading && <p className="text-muted">Lädt …</p>}
        {isError && <p className="text-warn-text">{error.message}</p>}
        {data && (
          <table className="mt-3 w-full min-w-[720px] border-collapse text-[13px]">
            <thead>
              <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="px-2.5 py-2 font-semibold">MODUL</th>
                <th className="px-2.5 py-2 font-semibold">VERSION</th>
                <th className="px-2.5 py-2 font-semibold">BRAUCHT</th>
                <th className="px-2.5 py-2 font-semibold">IN DIESEM MANDANTEN</th>
                <th className="px-2.5 py-2 font-semibold">
                  <span className="sr-only">Einstellungen</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-2.5 py-4 text-muted">
                    Keine Module installiert.
                  </td>
                </tr>
              )}
              {sorted.map((m) => (
                <tr key={m.id} className="border-b border-line-soft align-top">
                  <td className="px-2.5 py-3">
                    <div className="font-semibold">{m.name ?? m.id}</div>
                    {m.description && <div className="text-[12.5px] text-muted">{m.description}</div>}
                    <div className="font-mono text-[11.5px] text-muted">{m.id}</div>
                  </td>
                  <td className="px-2.5 py-3">{m.version ?? "–"}</td>
                  <td className="px-2.5 py-3 text-muted">{nameList(m.depends)}</td>
                  <td className="px-2.5 py-3">
                    {m.status === "active" ? (
                      <label className="inline-flex cursor-pointer items-center gap-2">
                        <input
                          type="checkbox"
                          role="switch"
                          aria-checked={m.active}
                          className="size-4 accent-[var(--color-accent)]"
                          checked={m.active}
                          disabled={!canManage || change.isPending}
                          aria-label={`${m.name ?? m.id} aktiv`}
                          onChange={(e) => void toggle(m, e.target.checked)}
                        />
                        {m.active ? "Aktiv" : "Aus"}
                      </label>
                    ) : (
                      <div className="flex flex-col gap-1">
                        <span>
                          <StatusPill status={m.status} />
                        </span>
                        {m.reason && <span className="text-[12.5px] text-muted">{m.reason}</span>}
                      </div>
                    )}
                  </td>
                  <td className="px-2.5 py-3 text-right">
                    {m.active && (m.settings || m.jobs) && canManage && (
                      <Link
                        to={`/system/module/${m.id}`}
                        className="inline-flex items-center gap-1 text-blue hover:underline"
                        aria-label={`Einstellungen von ${m.name ?? m.id}`}
                      >
                        <Settings size={14} aria-hidden="true" /> Einstellungen
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card>
        <CardTitle title="Module installieren und entfernen" sub="Auf dem Server, nicht im Browser" />
        <p className="mb-2 text-muted">
          Ein Modul bringt Programmcode mit. Installiert und entfernt wird es deshalb auf dem Server, danach die API neu
          starten. Neu installierte Module sind zunächst in keinem Mandanten aktiv.
        </p>
        <pre className="m-0 overflow-x-auto border border-line-soft bg-head p-3 text-[12.5px]">
          {`auvo-erp modules install <paket oder pfad>   # z. B. ../auvo-erp-lager
auvo-erp modules uninstall <modul-id>        # Daten bleiben erhalten
auvo-erp modules list                        # wo ist was aktiv`}
        </pre>
      </Card>
    </div>
  );
}
