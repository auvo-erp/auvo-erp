import { Plus } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { grantLabel, usePermissionCatalog, useRoles } from "../../api/access";
import { Button } from "../../components/form";
import { Card } from "../../components/ui";

export function RoleList() {
  const roles = useRoles();
  const catalog = usePermissionCatalog();
  const navigate = useNavigate();

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Rollen &amp; Rechte</h1>
          <p className="mt-1 mb-0 text-muted">
            Eine Rolle bündelt Rechte. Vergeben wird sie an Benutzer oder Gruppen; Rechte mehrerer Rollen addieren sich.
          </p>
        </div>
        <Button variant="primary" onClick={() => navigate("/system/rollen/neu")}>
          <Plus size={16} aria-hidden="true" /> Neue Rolle
        </Button>
      </div>

      <Card className="overflow-x-auto p-0">
        {roles.isError && <p className="m-5 text-warn-text">{roles.error.message}</p>}
        <table className="w-full min-w-[680px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">ROLLE</th>
              <th className="px-3 py-2.5 font-semibold">RECHTE</th>
              <th className="px-4 py-2.5 text-right font-semibold">VERGEBEN</th>
            </tr>
          </thead>
          <tbody>
            {roles.isLoading && (
              <tr>
                <td colSpan={3} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {roles.data?.map((r) => (
              <tr key={r.id} className="border-t border-line-soft align-top hover:bg-card-hover">
                <td className="px-4 py-3">
                  <Link to={`/system/rollen/${r.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {r.name}
                  </Link>
                  {r.is_system && <span className="ml-2 text-[11px] font-semibold text-faint">SYSTEM</span>}
                  {r.description && <div className="mt-0.5 text-[12.5px] text-muted">{r.description}</div>}
                </td>
                <td className="px-3 py-3 text-soft">
                  {r.permissions.length === 0
                    ? "–"
                    : r.permissions.map((g) => grantLabel(g, catalog.data)).join(", ")}
                </td>
                <td className="whitespace-nowrap px-4 py-3 text-right text-soft">
                  {r.user_count} Benutzer · {r.group_count} Gruppen
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
