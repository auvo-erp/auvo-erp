import { Archive, ArchiveRestore, Eye, Pencil, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError } from "../../api/http";
import {
  type LetterTemplate,
  useArchiveLetterTemplate,
  useLetterTemplates,
  useLetterVariables,
  usePreviewLetterTemplate,
  useSaveLetterTemplate,
} from "../../api/letters";
import { Button, Checkbox, ErrorBox, Field, Input, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

/** Briefvorlagen: Betreff und Text für „Brief schreiben“ in der Kundenakte. */
export function LetterTemplates() {
  const [archived, setArchived] = useState(false);
  const list = useLetterTemplates(archived);
  const archive = useArchiveLetterTemplate();
  const [editing, setEditing] = useState<LetterTemplate | "new" | null>(null);

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Briefvorlagen</h1>
        <p className="mt-1 mb-0 text-muted">
          Betreff und Text für „Brief schreiben“ in der Kundenakte, z. B. „Terminbestätigung“ oder „Preisänderung“.
          Anschrift, Anrede, Grußformel und Layout kommen aus der Dokumentvorlage „Brief an Kunden“.
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Checkbox label="Archivierte zeigen" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
        {!editing && (
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={15} aria-hidden="true" /> Briefvorlage anlegen
          </Button>
        )}
      </div>
      {editing && (
        <TemplateForm
          key={editing === "new" ? "new" : editing.id}
          template={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      <ErrorBox message={list.error?.message ?? archive.error?.message} />
      {list.data?.length === 0 && !editing && (
        <Card>
          <p className="m-0 text-muted">{archived ? "Keine Briefvorlagen." : "Noch keine Briefvorlagen."}</p>
        </Card>
      )}
      {list.data?.map((t) => (
        <Card key={t.id} className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="font-semibold">
              {t.name}
              {t.archived_at && <span className="ml-2 text-[12px] font-normal text-muted">(archiviert)</span>}
            </div>
            <div className="mt-0.5 text-[12.5px] text-muted">{t.subject}</div>
          </div>
          <div className="flex gap-2">
            {!t.archived_at && (
              <Button variant="secondary" onClick={() => setEditing(t)}>
                <Pencil size={15} aria-hidden="true" /> Bearbeiten
              </Button>
            )}
            <Button
              variant="ghost"
              disabled={archive.isPending}
              aria-label={t.archived_at ? `${t.name} wiederherstellen` : `${t.name} archivieren`}
              onClick={() => archive.mutate({ id: t.id, restore: !!t.archived_at })}
            >
              {t.archived_at ? <ArchiveRestore size={15} aria-hidden="true" /> : <Archive size={15} aria-hidden="true" />}
            </Button>
          </div>
        </Card>
      ))}
    </div>
  );
}

function TemplateForm({ template, onClose }: { template: LetterTemplate | null; onClose: () => void }) {
  const save = useSaveLetterTemplate(template?.id ?? null);
  const preview = usePreviewLetterTemplate();
  const variables = useLetterVariables();
  const [name, setName] = useState(template?.name ?? "");
  const [subject, setSubject] = useState(template?.subject ?? "");
  const [body, setBody] = useState(template?.body ?? "");
  const failed = save.error ?? preview.error;
  const err = failed instanceof ApiError ? failed : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await save.mutateAsync({ name: name.trim(), subject, body });
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <CardTitle title={template ? "Briefvorlage bearbeiten" : "Briefvorlage anlegen"} />
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <Field label="Name *" error={err?.fields.name} hint="So erscheint sie in der Auswahl">
          {(fid) => <Input id={fid} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Betreff *" error={err?.fields.subject}>
          {(fid) => <Input id={fid} value={subject} maxLength={255} onChange={(e) => setSubject(e.target.value)} />}
        </Field>
        <Field label="Text *" error={err?.fields.body} hint="ohne Anrede und Grußformel, die setzt die Dokumentvorlage">
          {(fid) => <Textarea id={fid} rows={10} value={body} onChange={(e) => setBody(e.target.value)} className="font-mono" />}
        </Field>
        <details className="text-[12.5px] text-muted">
          <summary className="cursor-pointer">Platzhalter</summary>
          <ul className="mt-2 mb-0 grid gap-1 pl-4">
            {Object.entries(variables.data ?? {}).map(([k, desc]) => (
              <li key={k}>
                <code className="text-text">{`{{ ${k} }}`}</code> – {desc}
              </li>
            ))}
          </ul>
        </details>
        {preview.data && (
          <div role="status" className="flex flex-col gap-2 border border-line bg-head p-3.5">
            <div className="text-[12.5px] text-muted">Vorschau mit Beispielwerten</div>
            <div className="font-semibold">{preview.data.subject}</div>
            <pre className="m-0 whitespace-pre-wrap font-sans text-[13px]">{preview.data.body}</pre>
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
          <Button variant="secondary" disabled={preview.isPending || !subject || !body} onClick={() => preview.mutate({ subject, body })}>
            <Eye size={15} aria-hidden="true" /> Vorschau
          </Button>
          <Button variant="primary" type="submit" disabled={save.isPending}>
            Speichern
          </Button>
        </div>
      </form>
    </Card>
  );
}
