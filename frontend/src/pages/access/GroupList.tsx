import { Plus } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { useGroups, useRoles } from "../../api/access";
import { useCan } from "../../api/auth";
import { Button } from "../../components/form";
import { Card } from "../../components/ui";

export function GroupList() {
  const groups = useGroups();
  const roles = useRoles();
  const canEdit = useCan("roles.manage");
  const navigate = useNavigate();
  const roleName = (id: string) => roles.data?.find((r) => r.id === id)?.name ?? "…";

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Gruppen</h1>
          <p className="mt-1 mb-0 text-muted">Teams wie „Werkstatt“ oder „Büro“. Rollen einer Gruppe gelten für alle Mitglieder.</p>
        </div>
        {canEdit && (
          <Button variant="primary" onClick={() => navigate("/system/gruppen/neu")}>
            <Plus size={16} aria-hidden="true" /> Neue Gruppe
          </Button>
        )}
      </div>

      <Card className="overflow-x-auto p-0">
        {groups.isError && <p className="m-5 text-warn-text">{groups.error.message}</p>}
        <table className="w-full min-w-[560px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">GRUPPE</th>
              <th className="px-3 py-2.5 font-semibold">ROLLEN</th>
              <th className="px-4 py-2.5 text-right font-semibold">MITGLIEDER</th>
            </tr>
          </thead>
          <tbody>
            {groups.isLoading && (
              <tr>
                <td colSpan={3} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {groups.data?.length === 0 && (
              <tr>
                <td colSpan={3} className="px-4 py-5 text-muted">
                  Noch keine Gruppen.
                </td>
              </tr>
            )}
            {groups.data?.map((g) => (
              <tr key={g.id} className="border-t border-line-soft align-top hover:bg-card-hover">
                <td className="px-4 py-3">
                  <Link to={`/system/gruppen/${g.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {g.name}
                  </Link>
                  {g.description && <div className="mt-0.5 text-[12.5px] text-muted">{g.description}</div>}
                </td>
                <td className="px-3 py-3 text-soft">{g.role_ids.map(roleName).join(", ") || "–"}</td>
                <td className="px-4 py-3 text-right text-soft">{g.member_ids.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
