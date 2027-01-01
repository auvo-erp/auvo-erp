import { Archive, ArchiveRestore, Download, Eye, Star, Upload } from "lucide-react";
import { useState } from "react";

import type { DocumentKind, DocumentTemplate } from "../../api/documents";
import {
  builtinTemplateUrl,
  templateFileUrl,
  useDocumentKinds,
  useDocumentTemplates,
  usePreview,
  useUpdateTemplate,
  useUploadTemplate,
} from "../../api/documents";
import { ApiError, saveBlob } from "../../api/http";
import { Button, Checkbox, ErrorBox, Field, FieldAction, Input } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

export function DocumentTemplates() {
  const [archived, setArchived] = useState(false);
  const kinds = useDocumentKinds();
  const templates = useDocumentTemplates(archived);
  const preview = usePreview();

  function showPreview(kind: DocumentKind, template?: DocumentTemplate) {
    preview.mutate(
      { kind: kind.key, templateId: template?.id },
      { onSuccess: (pdf) => saveBlob(pdf, `Vorschau ${template?.name ?? kind.label}.pdf`) },
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Dokumentvorlagen</h1>
          <p className="mt-1 mb-0 max-w-3xl text-muted">
            Vorlagen sind LibreOffice-Dokumente (.odt) mit Platzhaltern wie in Dolibarr, z. B.{" "}
            <code>{"{company_name}"}</code> und Zeilen zwischen <code>[!-- BEGIN row.lines --]</code> und{" "}
            <code>[!-- END row.lines --]</code>. Bilder mit dem Namen „logo“ oder „girocode“ (Format → Name) werden
            ersetzt. Die Vorschau zeigt in jedem Platzhalter seinen Namen.
          </p>
        </div>
        <Checkbox label="Archivierte anzeigen" checked={archived} onChange={(e) => setArchived(e.target.checked)} />
      </div>
      <ErrorBox message={kinds.error?.message ?? templates.error?.message ?? preview.error?.message} />
      {preview.isPending && (
        <p role="status" className="m-0 text-muted">
          PDF wird erzeugt …
        </p>
      )}
      {kinds.data?.map((kind) => (
        <KindCard
          key={kind.key}
          kind={kind}
          archived={archived}
          templates={templates.data?.filter((t) => t.kind === kind.key) ?? []}
          onPreview={(t) => showPreview(kind, t)}
          busy={preview.isPending}
        />
      ))}
    </div>
  );
}

function KindCard({
  kind,
  templates,
  archived,
  onPreview,
  busy,
}: {
  kind: DocumentKind;
  templates: DocumentTemplate[];
  archived: boolean;
  onPreview: (t?: DocumentTemplate) => void;
  busy: boolean;
}) {
  const update = useUpdateTemplate();
  const hasDefault = templates.some((t) => t.is_default);

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title={kind.label}
        sub={
          hasDefault || archived
            ? kind.key
            : `${kind.key} · ${kind.has_builtin_template ? "verwendet die mitgelieferte Vorlage" : "keine Vorlage"}`
        }
      />
      {templates.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {templates.map((t) => (
            <li key={t.id} className="flex flex-col gap-1 border border-line px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{t.name}</span>
                {t.is_default && <span className="bg-good-bg px-1.5 text-[12px] text-good-text">Standard</span>}
                <span className="text-[12px] text-muted">{t.filename}</span>
                <span className="ml-auto flex flex-wrap gap-1.5">
                  {!t.archived && !t.is_default && (
                    <Button onClick={() => update.mutate({ id: t.id, is_default: true })}>
                      <Star size={15} aria-hidden="true" /> Als Standard
                    </Button>
                  )}
                  {!t.archived && (
                    <Button onClick={() => onPreview(t)} disabled={busy}>
                      <Eye size={15} aria-hidden="true" /> Vorschau
                    </Button>
                  )}
                  <a
                    href={templateFileUrl(t.id)}
                    download={t.filename}
                    aria-label={`${t.name} herunterladen`}
                    className="inline-flex items-center border border-line px-2 hover:bg-card-hover"
                  >
                    <Download size={15} aria-hidden="true" />
                  </a>
                  <Button
                    aria-label={t.archived ? `${t.name} wiederherstellen` : `${t.name} archivieren`}
                    onClick={() => update.mutate({ id: t.id, archived: !t.archived })}
                  >
                    {t.archived ? <ArchiveRestore size={15} aria-hidden="true" /> : <Archive size={15} aria-hidden="true" />}
                  </Button>
                </span>
              </div>
              <CheckResult template={t} />
            </li>
          ))}
        </ul>
      )}
      <ErrorBox message={update.error?.message} />
      {!archived && (
        <>
          <div className="flex flex-wrap gap-2">
            {kind.has_builtin_template && (
              <a
                href={builtinTemplateUrl(kind.key)}
                download={`${kind.key}.odt`}
                className="inline-flex items-center gap-1.5 border border-line px-3 py-1.5 hover:bg-card-hover"
              >
                <Download size={15} aria-hidden="true" /> Mitgelieferte Vorlage herunterladen
              </a>
            )}
            {!hasDefault && kind.has_builtin_template && (
              <Button onClick={() => onPreview()} disabled={busy}>
                <Eye size={15} aria-hidden="true" /> Vorschau mitgelieferte Vorlage
              </Button>
            )}
          </div>
          <UploadForm kind={kind} first={templates.length === 0} />
          <Placeholders kind={kind} />
        </>
      )}
    </Card>
  );
}

function CheckResult({ template: t }: { template: DocumentTemplate }) {
  const problems = [...t.check.unknown, ...t.check.unknown_blocks];
  if (!problems.length) return null;
  return (
    <p className="m-0 text-[13px] text-warn-text">
      Unbekannt (bleibt leer): {problems.map((p) => `{${p}}`).join(", ")}
    </p>
  );
}

function UploadForm({ kind, first }: { kind: DocumentKind; first: boolean }) {
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [isDefault, setIsDefault] = useState(first);
  const upload = useUploadTemplate();
  const f = upload.error instanceof ApiError ? upload.error.fields : {};

  return (
    <form
      className="flex flex-wrap items-start gap-3 border-t border-line-soft pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!file) return;
        upload.mutate(
          { kind: kind.key, name: name.trim() || file.name.replace(/\.odt$/i, ""), file, is_default: isDefault },
          {
            onSuccess: () => {
              setName("");
              setFile(null);
              setIsDefault(false);
            },
          },
        );
      }}
    >
      <Field label="Neue Vorlage (.odt)" error={f.file} className="min-w-64">
        {(id) => (
          <Input
            id={id}
            key={file ? "datei" : "leer"}
            type="file"
            accept=".odt,application/vnd.oasis.opendocument.text"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        )}
      </Field>
      <Field label="Name" error={f.name} hint="Leer = Dateiname" className="min-w-48 flex-1">
        {(id) => <Input id={id} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />}
      </Field>
      <FieldAction>
        <Checkbox label="Als Standard" checked={isDefault} onChange={(e) => setIsDefault(e.target.checked)} />
        <Button type="submit" variant="primary" disabled={!file || upload.isPending}>
          <Upload size={15} aria-hidden="true" /> Hochladen
        </Button>
      </FieldAction>
      {upload.data && <CheckResult template={upload.data} />}
      {upload.error && !Object.keys(f).length && <ErrorBox message={upload.error.message} />}
    </form>
  );
}

function Placeholders({ kind }: { kind: DocumentKind }) {
  return (
    <details className="text-[13px]">
      <summary className="cursor-pointer text-muted">Verfügbare Platzhalter</summary>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5">
        {kind.variables.map((v) => (
          <Entry key={v.name} name={`{${v.name}}`} description={v.description} />
        ))}
        {Object.entries(kind.rows).map(([block, cols]) => (
          <Entry
            key={block}
            name={`[!-- BEGIN row.${block} --]`}
            description={`Zeilen: ${cols.map((c) => `{${c.name}} ${c.description}`).join(", ")}`}
          />
        ))}
        {kind.images.map((v) => (
          <Entry key={v.name} name={`Bild „${v.name}“`} description={v.description} />
        ))}
      </dl>
    </details>
  );
}

function Entry({ name, description }: { name: string; description: string }) {
  return (
    <>
      <dt>
        <code>{name}</code>
      </dt>
      <dd className="m-0 text-muted">{description}</dd>
    </>
  );
}
