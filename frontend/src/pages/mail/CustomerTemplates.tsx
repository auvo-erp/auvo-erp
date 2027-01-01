import { Archive, ArchiveRestore, Eye, Pencil, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError } from "../../api/http";
import {
  type CustomerTemplate,
  useArchiveCustomerTemplate,
  useCustomerTemplates,
  useCustomerVariables,
  usePreviewCustomerTemplate,
  usePurposes,
  useSaveCustomerTemplate,
} from "../../api/mail";
import { Button, Checkbox, ErrorBox, Field, Input, Select, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

/** Eigene Vorlagen für Mails an Kunden (Auswahl im Formular „E-Mail schreiben“). */
export function CustomerTemplates() {
  const [archived, setArchived] = useState(false);
  const list = useCustomerTemplates(archived);
  const archive = useArchiveCustomerTemplate();
  const [editing, setEditing] = useState<CustomerTemplate | "new" | null>(null);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Checkbox label="Archivierte zeigen" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
        {!editing && (
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={15} aria-hidden="true" /> Kundenvorlage anlegen
          </Button>
        )}
      </div>
      {editing && <TemplateForm template={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      <ErrorBox message={list.error?.message ?? archive.error?.message} />
      {list.data?.length === 0 && !editing && (
        <Card>
          <p className="m-0 text-muted">
            Noch keine Kundenvorlagen. Vorlagen füllen Betreff und Text im Formular „E-Mail schreiben“ der Kundenakte,
            z. B. „Unterlagen anfordern“ oder „Termin bestätigen“.
          </p>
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

function TemplateForm({ template, onClose }: { template: CustomerTemplate | null; onClose: () => void }) {
  const save = useSaveCustomerTemplate(template?.id ?? null);
  const preview = usePreviewCustomerTemplate();
  const purposes = usePurposes();
  const variables = useCustomerVariables();
  const [name, setName] = useState(template?.name ?? "");
  const [purpose, setPurpose] = useState(template?.purpose ?? "general");
  const [subject, setSubject] = useState(template?.subject ?? "");
  const [body, setBody] = useState(template?.body ?? "{{ anrede }},\n\n\n\nViele Grüße\n{{ mein_name }}");
  const err = (save.error ?? preview.error) instanceof ApiError ? ((save.error ?? preview.error) as ApiError) : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await save.mutateAsync({ name: name.trim(), purpose, subject, body });
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <CardTitle title={template ? "Kundenvorlage bearbeiten" : "Kundenvorlage anlegen"} />
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name *" error={err?.fields.name} hint="So erscheint sie in der Auswahl">
            {(fid) => <Input id={fid} value={name} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label="Mailkonto" error={err?.fields.purpose} hint="Vorschlag im Formular, änderbar">
            {(fid) => (
              <Select id={fid} value={purpose} onChange={(e) => setPurpose(e.target.value)}>
                {purposes.data
                  ?.filter((p) => p.key !== "system")
                  .map((p) => (
                    <option key={p.key} value={p.key}>
                      {p.label}
                    </option>
                  ))}
              </Select>
            )}
          </Field>
        </div>
        <Field label="Betreff *" error={err?.fields.subject}>
          {(fid) => <Input id={fid} value={subject} onChange={(e) => setSubject(e.target.value)} />}
        </Field>
        <Field label="Text *" error={err?.fields.body}>
          {(fid) => <Textarea id={fid} rows={10} value={body} onChange={(e) => setBody(e.target.value)} className="font-mono" />}
        </Field>
        <details className="text-[12.5px] text-muted" open>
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
            <div className="text-[12.5px] text-muted">Vorschau mit Beispielwerten (ohne Signatur)</div>
            <div className="font-semibold">{preview.data.subject}</div>
            <pre className="m-0 whitespace-pre-wrap font-sans text-[13px]">{preview.data.body}</pre>
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
          <Button
            variant="secondary"
            disabled={preview.isPending || !subject || !body}
            onClick={() => preview.mutate({ subject, body })}
          >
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
