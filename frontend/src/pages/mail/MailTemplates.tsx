import { Eye, RotateCcw } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError } from "../../api/http";
import { type MailTemplate, useMailTemplates, usePreviewTemplate, useResetTemplate, useSaveTemplate } from "../../api/mail";
import { Button, ErrorBox, Field, Input, Textarea } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

export function MailTemplates() {
  const templates = useMailTemplates();
  if (templates.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (templates.isError) return <ErrorBox message={templates.error.message} />;
  return (
    <div className="flex flex-col gap-4">
      {templates.data?.map((t) => <TemplateCard key={t.key} template={t} />)}
    </div>
  );
}

function TemplateCard({ template: t }: { template: MailTemplate }) {
  const save = useSaveTemplate(t.key);
  const reset = useResetTemplate(t.key);
  const preview = usePreviewTemplate(t.key);
  const [subject, setSubject] = useState(t.subject);
  const [body, setBody] = useState(t.body);
  const err = (save.error ?? preview.error) instanceof ApiError ? ((save.error ?? preview.error) as ApiError) : null;
  const dirty = subject !== t.subject || body !== t.body;

  async function submit(e: FormEvent) {
    e.preventDefault();
    preview.reset();
    await save.mutateAsync({ subject, body }).catch(() => undefined);
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <CardTitle title={t.label} sub={t.description} />
          <span className="whitespace-nowrap border border-line px-2 py-0.5 text-[11px] font-semibold text-soft">
            {t.customized ? "Angepasst" : "Standard"}
          </span>
        </div>
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <Field label="Betreff" error={err?.fields.subject}>
          {(id) => <Input id={id} value={subject} onChange={(e) => setSubject(e.target.value)} />}
        </Field>
        <Field label="Text" error={err?.fields.body}>
          {(id) => <Textarea id={id} rows={9} value={body} onChange={(e) => setBody(e.target.value)} className="font-mono" />}
        </Field>
        <details className="text-[12.5px] text-muted">
          <summary className="cursor-pointer">Platzhalter</summary>
          <ul className="mt-2 mb-0 grid gap-1 pl-4">
            {Object.entries(t.variables).map(([k, desc]) => (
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
        {save.isSuccess && !dirty && (
          <p role="status" className="m-0 text-good-text">
            Gespeichert.
          </p>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          {t.customized && (
            <Button
              variant="ghost"
              disabled={reset.isPending}
              onClick={async () => {
                if (!confirm(`Vorlage „${t.label}“ auf den Standardtext zurücksetzen?`)) return;
                // Standardtext vom Server in die Eingaben übernehmen (nach Speichern stimmen sie schon)
                const fresh = await reset.mutateAsync().catch(() => undefined);
                if (fresh) {
                  setSubject(fresh.subject);
                  setBody(fresh.body);
                }
              }}
            >
              <RotateCcw size={15} aria-hidden="true" /> Standard
            </Button>
          )}
          <Button variant="secondary" disabled={preview.isPending} onClick={() => preview.mutate({ subject, body })}>
            <Eye size={15} aria-hidden="true" /> Vorschau
          </Button>
          <Button variant="primary" type="submit" disabled={!dirty || save.isPending}>
            Speichern
          </Button>
        </div>
      </form>
    </Card>
  );
}
