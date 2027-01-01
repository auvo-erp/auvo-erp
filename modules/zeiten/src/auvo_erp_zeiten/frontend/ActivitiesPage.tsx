import { Pencil } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Badge, Button, Card, CardTitle, ErrorBox, IconButton, Input } from "@auvo/core";

import { type Activity, useActivities, useSaveActivity } from "./api";

/** Tätigkeiten anlegen, umbenennen und ausblenden. */
export function ActivitiesPage() {
  const list = useActivities();
  const save = useSaveActivity();
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function run(body: { id?: string; name: string; active: boolean }): Promise<boolean> {
    setMessage(null);
    if (!body.name.trim()) {
      setMessage("Bitte einen Namen eingeben");
      return false;
    }
    try {
      await save.mutateAsync({ ...body, name: body.name.trim() });
      return true;
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
      return false;
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    if (await run({ name, active: true })) setName("");
  }

  async function rename(e: FormEvent, a: Activity) {
    e.preventDefault();
    if (editing && (await run({ id: a.id, name: editing.name, active: a.active }))) setEditing(null);
  }

  return (
    <div className="flex max-w-2xl flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Tätigkeiten</h1>
      <Card>
        <CardTitle title="Wofür du Zeit erfasst" sub="Ausgeblendete stehen nicht mehr zur Auswahl; schon erfasste Zeiten bleiben." />
        <ErrorBox message={message ?? list.error?.message} />
        <ul className="m-0 mt-3 flex list-none flex-col p-0">
          {list.data?.map((a) => (
            <li key={a.id} className="flex min-h-[50px] flex-wrap items-center gap-2 border-t border-line-soft py-1.5">
              {editing?.id === a.id ? (
                <form onSubmit={(e) => void rename(e, a)} className="flex flex-1 gap-2">
                  <Input
                    aria-label={`Neuer Name für ${a.name}`}
                    maxLength={60}
                    value={editing.name}
                    onChange={(e) => setEditing({ id: a.id, name: e.target.value })}
                  />
                  <Button type="submit" variant="primary" disabled={save.isPending}>
                    Speichern
                  </Button>
                  <Button variant="ghost" onClick={() => setEditing(null)}>
                    Abbrechen
                  </Button>
                </form>
              ) : (
                <>
                  <span className={`flex-1 ${a.active ? "" : "text-muted"}`}>{a.name}</span>
                  {!a.active && <Badge tone="neutral">Ausgeblendet</Badge>}
                  <IconButton label={`Umbenennen: ${a.name}`} onClick={() => setEditing({ id: a.id, name: a.name })}>
                    <Pencil size={15} aria-hidden="true" />
                  </IconButton>
                  <Button
                    variant="ghost"
                    disabled={save.isPending}
                    aria-label={`${a.active ? "Ausblenden" : "Einblenden"}: ${a.name}`}
                    onClick={() => void run({ ...a, active: !a.active })}
                  >
                    {a.active ? "Ausblenden" : "Einblenden"}
                  </Button>
                </>
              )}
            </li>
          ))}
        </ul>
        <form onSubmit={(e) => void add(e)} className="flex gap-2 border-t border-line-soft pt-3">
          <Input aria-label="Neue Tätigkeit" placeholder="Neue Tätigkeit" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
          <Button type="submit" disabled={save.isPending}>
            Hinzufügen
          </Button>
        </form>
      </Card>
    </div>
  );
}
