import { useState } from "react";
import { Link } from "react-router";

import {
  grantLabel,
  type UserAccess,
  useGroups,
  usePermissionCatalog,
  useRoles,
  useSetUserRoles,
  useUserAccess,
} from "../../api/access";
import { Button, Checkbox, ErrorBox } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

/** Rollen direkt vergeben; Gruppen und wirksame Rechte anzeigen. */
export function UserRoles({ userId }: { userId: string }) {
  const access = useUserAccess(userId);
  if (access.isLoading) return <Card>Lädt …</Card>;
  if (access.isError) return <ErrorBox message={access.error.message} />;
  // Auswahl erst mit geladenen Daten; key: anderer Benutzer = neue Auswahl
  return <UserRolesEditor key={userId} userId={userId} a={access.data!} />;
}

function UserRolesEditor({ userId, a }: { userId: string; a: UserAccess }) {
  const roles = useRoles();
  const groups = useGroups();
  const catalog = usePermissionCatalog();
  const setRoles = useSetUserRoles(userId);
  const [selected, setSelected] = useState<string[]>(a.role_ids);
  const [saved, setSaved] = useState(false);
  const dirty = selected.toSorted().join() !== a.role_ids.toSorted().join();
  const memberOf = groups.data?.filter((g) => a.group_ids.includes(g.id)) ?? [];

  return (
    <Card className="flex flex-col gap-3 lg:col-span-2">
      <CardTitle title="Rollen und Rechte" sub="Rechte aus direkten Rollen und Gruppen addieren sich" />
      <ErrorBox message={setRoles.error?.message} />
      <div className="grid gap-4 md:grid-cols-3">
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-2 text-[12px] font-semibold uppercase tracking-[0.1em] text-muted">Direkte Rollen</legend>
          {roles.data?.map((r) => (
            <Checkbox
              key={r.id}
              label={r.name}
              checked={selected.includes(r.id)}
              onChange={(e) => {
                setSaved(false);
                setSelected((s) => (e.target.checked ? [...s, r.id] : s.filter((x) => x !== r.id)));
              }}
            />
          ))}
          <div className="mt-1 flex items-center gap-3">
            <Button
              variant="primary"
              disabled={!dirty || setRoles.isPending}
              onClick={async () => {
                try {
                  await setRoles.mutateAsync(selected);
                  setSaved(true);
                } catch {
                  /* angezeigt über ErrorBox */
                }
              }}
            >
              Rollen speichern
            </Button>
            {saved && !dirty && (
              <span role="status" className="text-good-text">
                Gespeichert
              </span>
            )}
          </div>
        </fieldset>
        <div>
          <div className="mb-2 text-[12px] font-semibold uppercase tracking-[0.1em] text-muted">Gruppen</div>
          {memberOf.length === 0 ? (
            <p className="m-0 text-muted">Keine</p>
          ) : (
            <ul className="m-0 list-none p-0">
              {memberOf.map((g) => (
                <li key={g.id} className="py-1">
                  <Link to={`/system/gruppen/${g.id}`} className="text-blue">
                    {g.name}
                  </Link>
                  <span className="text-muted">
                    {" "}
                    · {g.role_ids.map((id) => roles.data?.find((r) => r.id === id)?.name).filter(Boolean).join(", ") || "ohne Rolle"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <div className="mb-2 text-[12px] font-semibold uppercase tracking-[0.1em] text-muted">Wirksame Rechte</div>
          {a.permissions.length === 0 ? (
            <p className="m-0 text-muted">Keine. Ohne Rolle sieht der Benutzer nur die Übersicht und das eigene Konto.</p>
          ) : (
            <ul className="m-0 list-disc pl-5">
              {a.permissions.map((p) => (
                <li key={p}>{grantLabel(p, catalog.data)}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Card>
  );
}
