import { Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { type Role, usePermissionCatalog, useDeleteRole, useRole, useSaveRole } from "../../api/access";
import { ApiError } from "../../api/http";
import { Button, ErrorBox, Field, Input, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { PermissionMatrix } from "./PermissionMatrix";

export function RoleForm() {
  const { id } = useParams();
  const editing = !!id && id !== "neu";
  const role = useRole(editing ? id : undefined);

  if (editing && role.isLoading) return <p className="text-muted">Lädt …</p>;
  if (editing && role.isError) return <ErrorBox message={role.error.message} />;
  // Formular erst mit geladenen Daten; key: anderer Datensatz = neues Formular
  return <RoleEditor key={id ?? "neu"} role={editing ? role.data : undefined} />;
}

function RoleEditor({ role }: { role: Role | undefined }) {
  const editing = role !== undefined;
  const catalog = usePermissionCatalog();
  const save = useSaveRole(role?.id);
  const remove = useDeleteRole();
  const navigate = useNavigate();
  const [name, setName] = useState(role?.name ?? "");
  const [description, setDescription] = useState(role?.description ?? "");
  const [permissions, setPermissions] = useState<string[]>(role?.permissions ?? []);
  const err = (save.error ?? remove.error) instanceof ApiError ? ((save.error ?? remove.error) as ApiError) : null;
  const isAdmin = role?.key === "admin";

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const body = { name: name.trim(), description: description.trim() || null, ...(isAdmin ? {} : { permissions }) };
      const saved = await save.mutateAsync(body);
      if (!editing) navigate(`/system/rollen/${saved.id}`, { replace: true });
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <form onSubmit={submit} className="flex max-w-[900px] flex-col gap-4" noValidate>
      <div>
        <div className="text-[12.5px] text-muted">
          <Link to="/system/rollen" className="text-muted no-underline hover:text-text">
            Rollen &amp; Rechte
          </Link>{" "}
          / {editing ? role?.name : "Neue Rolle"}
        </div>
        <h1 className="mt-1 mb-0 text-xl font-semibold tracking-tight">{editing ? role?.name : "Neue Rolle"}</h1>
      </div>

      <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />

      <Card className="flex flex-col gap-3">
        <CardTitle title="Rolle" sub={role?.is_system ? "Systemrolle: kann angepasst, aber nicht gelöscht werden" : undefined} />
        <Field label="Name *" error={err?.fields.name}>
          {(fid) => <Input id={fid} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Beschreibung">
          {(fid) => <Textarea id={fid} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />}
        </Field>
      </Card>

      <Card className="flex flex-col gap-3">
        <CardTitle
          title="Rechte"
          sub={isAdmin ? "Die Rechte des Administrators sind fest." : "Du kannst nur Rechte vergeben, die du selbst hast."}
        />
        {catalog.isLoading && <p className="m-0 text-muted">Lädt …</p>}
        {catalog.data && (
          <PermissionMatrix catalog={catalog.data} value={permissions} onChange={setPermissions} disabled={isAdmin} />
        )}
      </Card>

      <div className="flex flex-wrap justify-between gap-2">
        <div>
          {editing && role && !role.is_system && (
            <Button
              variant="danger"
              disabled={remove.isPending}
              onClick={async () => {
                if (!confirm(`Rolle „${role.name}“ löschen? Sie wird allen Benutzern und Gruppen entzogen.`)) return;
                try {
                  await remove.mutateAsync(role.id);
                  navigate("/system/rollen", { replace: true });
                } catch {
                  /* angezeigt über err */
                }
              }}
            >
              <Trash2 size={15} aria-hidden="true" /> Löschen
            </Button>
          )}
        </div>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={() => navigate("/system/rollen")}>
            Abbrechen
          </Button>
          <Button variant="primary" type="submit" disabled={save.isPending || !name.trim()}>
            Speichern
          </Button>
        </div>
      </div>
    </form>
  );
}
