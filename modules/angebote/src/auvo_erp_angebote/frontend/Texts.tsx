import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  http,
  Input,
  Select,
  Textarea,
  useCan,
} from "@auvo/core";

import { TEXT_KIND_LABEL, type TextBlock, type TextKind, useAngeboteMutation, useTexts } from "./api";

const KINDS = Object.keys(TEXT_KIND_LABEL) as TextKind[];

function TextEditor({ existing, onDone }: { existing?: TextBlock; onDone: () => void }) {
  const [name, setName] = useState(existing?.name ?? "");
  const [kind, setKind] = useState<TextKind>(existing?.kind ?? "intro");
  const [text, setText] = useState(existing?.text ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const save = useAngeboteMutation((body: unknown) =>
    existing ? http.patch<TextBlock>(`/api/angebote/texts/${existing.id}`, body) : http.post<TextBlock>("/api/angebote/texts", body),
  );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      await save.mutateAsync({ name: name.trim(), kind, text });
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="grid items-start gap-3 md:grid-cols-[1fr_200px]">
        <Field label="Name" error={errors.name}>
          {(id) => <Input id={id} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Verwendung" error={errors.kind}>
          {(id) => (
            <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as TextKind)}>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {TEXT_KIND_LABEL[k]}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Text" error={errors.text}>
        {(id) => <Textarea id={id} rows={4} value={text} onChange={(e) => setText(e.target.value)} />}
      </Field>
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending}>
          {existing ? "Speichern" : "Anlegen"}
        </Button>
        <Button variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

export function Texts() {
  const canWrite = useCan("angebote.write");
  const [archived, setArchived] = useState(false);
  const texts = useTexts(archived);
  const [editing, setEditing] = useState<string | null>(null);
  const archive = useAngeboteMutation(({ id, value }: { id: string; value: boolean }) =>
    http.patch<TextBlock>(`/api/angebote/texts/${id}`, { archived: value }),
  );

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Textbausteine</h1>
        <p className="mt-1 mb-0 text-muted">
          Für Einleitung, Schlusstext und Textpositionen im Angebot. Die Gültigkeit neuer Angebote steht unter
          Einstellungen → Module → Angebote.
        </p>
      </div>

      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle title={archived ? "Alle Textbausteine" : "Textbausteine"} />
          <div className="flex items-center gap-3">
            <label className="inline-flex items-center gap-2 text-muted">
              <input
                type="checkbox"
                checked={archived}
                onChange={(e) => setArchived(e.target.checked)}
                className="size-4 accent-[var(--color-accent)]"
              />
              Archivierte anzeigen
            </label>
            {canWrite && editing !== "neu" && <Button onClick={() => setEditing("neu")}>Neuer Textbaustein</Button>}
          </div>
        </div>
        {texts.isError && <ErrorBox message={texts.error.message} />}
        {editing === "neu" && <TextEditor onDone={() => setEditing(null)} />}
        {texts.data?.length === 0 && editing !== "neu" && <p className="m-0 text-muted">Noch keine Textbausteine.</p>}
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {texts.data?.map((t) =>
            editing === t.id ? (
              <li key={t.id}>
                <TextEditor existing={t} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li key={t.id} className="flex items-start justify-between gap-3 border-t border-line-soft pt-2">
                <div className="min-w-0">
                  <div className="font-semibold">
                    {t.name} <span className="text-[12px] font-normal text-muted">· {TEXT_KIND_LABEL[t.kind]}</span>
                    {t.archived_at && <span className="text-[12px] font-normal text-warn-text"> · archiviert</span>}
                  </div>
                  <p className="m-0 whitespace-pre-line text-muted">{t.text}</p>
                </div>
                {canWrite && (
                  <div className="flex gap-2">
                    <Button variant="ghost" onClick={() => setEditing(t.id)}>
                      Bearbeiten
                    </Button>
                    <Button variant="ghost" onClick={() => archive.mutate({ id: t.id, value: !t.archived_at })}>
                      {t.archived_at ? "Wiederherstellen" : "Archivieren"}
                    </Button>
                  </div>
                )}
              </li>
            ),
          )}
        </ul>
      </Card>
    </div>
  );
}
