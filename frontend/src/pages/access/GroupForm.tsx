import { Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { type Group, useDeleteGroup, useGroup, useRoles, useSaveGroup } from "../../api/access";
import { useCan } from "../../api/auth";
import { ApiError } from "../../api/http";
import { useUsers } from "../../api/users";
import { Button, Checkbox, ErrorBox, Field, Input, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

const toggle = (list: string[], set: (v: string[]) => void, value: string, on: boolean) =>
  set(on ? [...list, value] : list.filter((v) => v !== value));

export function GroupForm() {
  const { id } = useParams();
  const editing = !!id && id !== "neu";
  const group = useGroup(editing ? id : undefined);

  if (editing && group.isLoading) return <p className="text-muted">Lädt …</p>;
  if (editing && group.isError) return <ErrorBox message={group.error.message} />;
  // Formular erst mit geladenen Daten; key: anderer Datensatz = neues Formular
  return <GroupEditor key={id ?? "neu"} group={editing ? group.data : undefined} />;
}

function GroupEditor({ group }: { group: Group | undefined }) {
  const editing = group !== undefined;
  const roles = useRoles();
  const users = useUsers();
  const canEdit = useCan("roles.manage");
  const save = useSaveGroup(group?.id);
  const remove = useDeleteGroup();
  const navigate = useNavigate();
  const [name, setName] = useState(group?.name ?? "");
  const [description, setDescription] = useState(group?.description ?? "");
  const [members, setMembers] = useState<string[]>(group?.member_ids ?? []);
  const [roleIds, setRoleIds] = useState<string[]>(group?.role_ids ?? []);
  const error = save.error ?? remove.error;
  const err = error instanceof ApiError ? error : null;


  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const saved = await save.mutateAsync({
        name: name.trim(),
        description: description.trim() || null,
        member_ids: members,
        role_ids: roleIds,
      });
      if (!editing) navigate(`/system/gruppen/${saved.id}`, { replace: true });
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <form onSubmit={submit} className="flex max-w-[900px] flex-col gap-4" noValidate>
      <div>
        <div className="text-[12.5px] text-muted">
          <Link to="/system/gruppen" className="text-muted no-underline hover:text-text">
            Gruppen
          </Link>{" "}
          / {editing ? group?.name : "Neue Gruppe"}
        </div>
        <h1 className="mt-1 mb-0 text-xl font-semibold tracking-tight">{editing ? group?.name : "Neue Gruppe"}</h1>
      </div>

      <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />

      <Card className="flex flex-col gap-3">
        <CardTitle title="Gruppe" />
        <Field label="Name *" error={err?.fields.name}>
          {(fid) => <Input id={fid} value={name} disabled={!canEdit} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Beschreibung">
          {(fid) => (
            <Textarea id={fid} rows={2} value={description} disabled={!canEdit} onChange={(e) => setDescription(e.target.value)} />
          )}
        </Field>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="flex flex-col gap-2">
          <CardTitle title="Rollen" sub="Gelten für alle Mitglieder" />
          {roles.data?.map((r) => (
            <Checkbox
              key={r.id}
              label={r.name}
              checked={roleIds.includes(r.id)}
              disabled={!canEdit}
              onChange={(e) => toggle(roleIds, setRoleIds, r.id, e.target.checked)}
            />
          ))}
        </Card>
        <Card className="flex flex-col gap-2">
          <CardTitle title="Mitglieder" />
          {users.data?.map((u) => (
            <Checkbox
              key={u.id}
              label={`${u.display_name} (${u.email})`}
              checked={members.includes(u.id)}
              disabled={!canEdit}
              onChange={(e) => toggle(members, setMembers, u.id, e.target.checked)}
            />
          ))}
        </Card>
      </div>

      {canEdit && (
        <div className="flex flex-wrap justify-between gap-2">
          <div>
            {editing && group && (
              <Button
                variant="danger"
                disabled={remove.isPending}
                onClick={async () => {
                  if (!confirm(`Gruppe „${group.name}“ löschen? Die Mitglieder verlieren deren Rollen.`)) return;
                  try {
                    await remove.mutateAsync(group.id);
                    navigate("/system/gruppen", { replace: true });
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
            <Button variant="ghost" onClick={() => navigate("/system/gruppen")}>
              Abbrechen
            </Button>
            <Button variant="primary" type="submit" disabled={save.isPending || !name.trim()}>
              Speichern
            </Button>
          </div>
        </div>
      )}
    </form>
  );
}
