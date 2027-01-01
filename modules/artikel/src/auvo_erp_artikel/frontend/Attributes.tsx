import { type FormEvent, useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, Field, FieldAction, http, Input, useCan } from "@auvo/core";

import { type Attribute, type AttributeValue, type ItemKind, useArtikelMutation, useAttributes } from "./api";

type ValueBody = { label?: string; code?: string; archived?: boolean };

function ValueRow({ value, canWrite }: { value: AttributeValue; canWrite: boolean }) {
  const [label, setLabel] = useState(value.label);
  const [code, setCode] = useState(value.code);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useArtikelMutation((body: ValueBody) => http.patch<AttributeValue>(`/api/artikel/values/${value.id}`, body));
  const archived = value.archived_at !== null;
  const changed = label.trim() !== value.label || code.trim().toUpperCase() !== value.code;

  async function run(body: ValueBody) {
    setErrors({});
    setMessage(null);
    try {
      await save.mutateAsync(body);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      if (Object.keys(err.fields).length === 0) setMessage(err.message);
    }
  }

  return (
    <li className="flex flex-col gap-1 border-t border-line-soft py-2.5 first:border-t-0">
      <div className="flex flex-wrap items-start gap-3">
        <Field label="Ausprägung" error={errors.label} className="min-w-[180px] flex-1">
          {(id) => <Input id={id} value={label} onChange={(e) => setLabel(e.target.value)} disabled={!canWrite || archived} maxLength={100} />}
        </Field>
        <Field label="Kürzel" error={errors.code} className="w-28">
          {(id) => <Input id={id} value={code} onChange={(e) => setCode(e.target.value)} disabled={!canWrite || archived} maxLength={10} />}
        </Field>
        {canWrite && (
          <FieldAction>
            {!archived && (
              <Button disabled={!changed || save.isPending} onClick={() => run({ label: label.trim(), code: code.trim() })}>
                Speichern
              </Button>
            )}
            <Button variant="ghost" disabled={save.isPending} onClick={() => run({ archived: !archived })}>
              {archived ? "Wiederherstellen" : "Archivieren"}
            </Button>
          </FieldAction>
        )}
      </div>
      <ErrorBox message={message} />
    </li>
  );
}

function AttributeCard({ attribute, canWrite }: { attribute: Attribute; canWrite: boolean }) {
  const [label, setLabel] = useState("");
  const [code, setCode] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const add = useArtikelMutation((body: { label: string; code: string; position: number }) =>
    http.post<AttributeValue>(`/api/artikel/attributes/${attribute.id}/values`, body),
  );
  const archive = useArtikelMutation((archived: boolean) => http.patch<Attribute>(`/api/artikel/attributes/${attribute.id}`, { archived }));
  const archived = attribute.archived_at !== null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    const position = Math.max(-1, ...attribute.values.map((v) => v.position)) + 1;
    try {
      await add.mutateAsync({ label: label.trim(), code: code.trim(), position });
      setLabel("");
      setCode("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      if (Object.keys(err.fields).length === 0) setMessage(err.message);
    }
  }

  return (
    <Card className={`flex flex-col gap-3 ${archived ? "opacity-70" : ""}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <CardTitle title={attribute.name} sub={archived ? "Archiviert" : `${attribute.values.length} Ausprägungen`} />
        {canWrite && (
          <Button variant="ghost" disabled={archive.isPending} onClick={() => archive.mutate(!archived)}>
            {archived ? "Wiederherstellen" : "Archivieren"}
          </Button>
        )}
      </div>
      <ul className="m-0 list-none p-0">
        {attribute.values.map((v) => (
          <ValueRow key={`${v.id}:${v.label}:${v.code}:${v.archived_at}`} value={v} canWrite={canWrite} />
        ))}
      </ul>
      {canWrite && !archived && (
        <form onSubmit={submit} className="flex flex-col gap-1 border-t border-line-soft pt-3">
          <div className="flex flex-wrap items-start gap-3">
            <Field label="Neue Ausprägung" error={errors.label} className="min-w-[180px] flex-1">
              {(id) => <Input id={id} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={100} placeholder="z. B. XL" />}
            </Field>
            <Field label="Kürzel" error={errors.code} hint="für die Nummer" className="w-28">
              {(id) => <Input id={id} value={code} onChange={(e) => setCode(e.target.value)} maxLength={10} />}
            </Field>
            <FieldAction>
              <Button type="submit" disabled={!label.trim() || !code.trim() || add.isPending}>
                Hinzufügen
              </Button>
            </FieldAction>
          </div>
          <ErrorBox message={message} />
        </form>
      )}
    </Card>
  );
}

/** Merkmale für Leistungen (`/artikel/leistungen/merkmale`, seit 0.9). */
export function ServiceAttributes() {
  return <Attributes kind="service" />;
}

/** Merkmale für Varianten, je Art; Unterpunkt von Artikel bzw. Dienstleistungen. */
export function Attributes({ kind = "product" }: { kind?: ItemKind }) {
  const canWrite = useCan("artikel.write");
  const [showArchived, setShowArchived] = useState(false);
  const attributes = useAttributes(kind, showArchived);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const create = useArtikelMutation((body: { name: string; position: number }) => http.post<Attribute>("/api/artikel/attributes", { ...body, kind }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const position = Math.max(-1, ...(attributes.data ?? []).map((a) => a.position)) + 1;
    try {
      await create.mutateAsync({ name: name.trim(), position });
      setName("");
    } catch (err) {
      if (err instanceof ApiError) setError(err.fields.name ?? err.message);
      else throw err;
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">
            {kind === "service" ? "Merkmale für Dienstleistungen" : "Merkmale für Artikel"}
          </h1>
          <p className="mt-1 mb-0 text-muted">
            {kind === "service" ? "Merkmale wie Fläche oder Verfahren" : "Merkmale wie Größe oder Farbe"} mit ihren
            Ausprägungen. Aus ihnen erzeugt der Artikel seine Varianten; das Kürzel wird an die Artikelnummer gehängt (z. B.
            10001-XL-RT).
          </p>
        </div>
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
      {canWrite && (
        <Card>
          <form onSubmit={submit} className="flex flex-wrap items-start gap-3">
            <Field label="Neues Merkmal" error={error ?? undefined} className="min-w-[220px] flex-1">
              {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder={kind === "service" ? "z. B. Fläche" : "z. B. Größe"} />}
            </Field>
            <FieldAction>
              <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending}>
                Anlegen
              </Button>
            </FieldAction>
          </form>
        </Card>
      )}
      {attributes.isError && <ErrorBox message={attributes.error.message} />}
      {attributes.data?.length === 0 && <p className="m-0 text-muted">Noch keine Merkmale.</p>}
      {attributes.data?.map((a) => (
        <AttributeCard key={a.id} attribute={a} canWrite={canWrite} />
      ))}
    </div>
  );
}
