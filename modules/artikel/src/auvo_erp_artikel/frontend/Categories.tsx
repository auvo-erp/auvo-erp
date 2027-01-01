import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, FieldAction, http, Input, useCan } from "@auvo/core";

import { GROUP_LABEL, type ItemKind, useArtikelMutation, useCategories, useManufacturers } from "./api";

type Named = { id: string; name: string; archived_at: string | null };

/** Eintrag einer Namensliste (Gruppe, Hersteller): umbenennen, archivieren. */
function NameRow({ entry, url, canWrite }: { entry: Named; url: string; canWrite: boolean }) {
  const [name, setName] = useState(entry.name);
  const [error, setError] = useState<string | null>(null);
  const save = useArtikelMutation((body: { name?: string; archived?: boolean }) => http.patch<Named>(`${url}/${entry.id}`, body));
  const run = async (body: { name?: string; archived?: boolean }) => {
    setError(null);
    try {
      await save.mutateAsync(body);
    } catch (err) {
      if (err instanceof ApiError) setError(err.message);
      else throw err;
    }
  };
  const archived = entry.archived_at !== null;

  return (
    <li className="flex flex-wrap items-start gap-3 border-t border-line-soft py-3 first:border-t-0">
      <Field label="Name" error={error ?? undefined} className="min-w-[220px] flex-1">
        {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} disabled={!canWrite || archived} maxLength={100} />}
      </Field>
      {canWrite && (
        <FieldAction>
          {!archived && (
            <Button disabled={save.isPending || name.trim() === entry.name || !name.trim()} onClick={() => run({ name: name.trim() })}>
              Umbenennen
            </Button>
          )}
          <Button variant="ghost" disabled={save.isPending} onClick={() => run({ archived: !archived })}>
            {archived ? "Wiederherstellen" : "Archivieren"}
          </Button>
        </FieldAction>
      )}
    </li>
  );
}

/** Dienstleistungsgruppen (`/artikel/leistungen/gruppen`, seit 0.9). */
export function ServiceCategories() {
  return <Categories kind="service" />;
}

/** Warengruppen bzw. Dienstleistungsgruppen; Unterpunkt von Artikel bzw. Dienstleistungen. */
export function Categories({ kind = "product" }: { kind?: ItemKind }) {
  const [showArchived, setShowArchived] = useState(false);
  const categories = useCategories(kind, showArchived);
  return (
    <NameList
      labels={GROUP_LABEL[kind]}
      url="/api/artikel/categories"
      extra={{ kind }}
      entries={categories}
      showArchived={showArchived}
      onShowArchived={setShowArchived}
    />
  );
}

const MANUFACTURER_LABEL = { one: "Hersteller", many: "Hersteller", example: "z. B. Fruit of the Loom" };

/** Hersteller (`/artikel/hersteller`, seit 0.55); Unterpunkt von Artikel. */
export function Manufacturers() {
  const [showArchived, setShowArchived] = useState(false);
  const manufacturers = useManufacturers(showArchived);
  return (
    <NameList
      labels={MANUFACTURER_LABEL}
      newLabel="Neuer Hersteller"
      url="/api/artikel/manufacturers"
      entries={manufacturers}
      showArchived={showArchived}
      onShowArchived={setShowArchived}
    />
  );
}

function NameList({
  labels,
  newLabel,
  url,
  extra = {},
  entries,
  showArchived,
  onShowArchived: setShowArchived,
}: {
  labels: { one: string; many: string; example: string };
  newLabel?: string;
  url: string;
  extra?: Record<string, string>;
  entries: { data?: Named[]; isError: boolean; error: Error | null };
  showArchived: boolean;
  onShowArchived: (v: boolean) => void;
}) {
  const canWrite = useCan("artikel.write");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const create = useArtikelMutation((body: { name: string }) => http.post<Named>(url, { ...body, ...extra }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await create.mutateAsync({ name: name.trim() });
      setName("");
    } catch (err) {
      if (err instanceof ApiError) setError(err.fields.name ?? err.message);
      else throw err;
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">{labels.many}</h1>
      {canWrite && (
        <Card>
          <form onSubmit={submit} className="flex flex-wrap items-start gap-3">
            <Field label={newLabel ?? `Neue ${labels.one}`} error={error ?? undefined} className="min-w-[220px] flex-1">
              {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder={labels.example} />}
            </Field>
            <FieldAction>
              <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>
                Anlegen
              </Button>
            </FieldAction>
          </form>
        </Card>
      )}
      <Card className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle title={`Vorhandene ${labels.many}`} />
          <label className="inline-flex items-center gap-2 text-muted">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
              className="size-4 accent-[var(--color-accent)]"
            />
            Archivierte anzeigen
          </label>
        </div>
        {entries.isError && <ErrorBox message={entries.error?.message} />}
        {entries.data?.length === 0 && <p className="m-0 text-muted">Noch keine {labels.many}.</p>}
        <ul className="m-0 list-none p-0">
          {entries.data?.map((c) => (
            <NameRow key={`${c.id}:${c.name}:${c.archived_at}`} entry={c} url={url} canWrite={canWrite} />
          ))}
        </ul>
      </Card>
    </div>
  );
}
