import { Paperclip, X } from "lucide-react";
import { type DragEvent, type FormEvent, useRef, useState } from "react";

import {
  ApiError,
  Button,
  ErrorBox,
  Field,
  formatDate,
  IconButton,
  Input,
  Select,
  Textarea,
  useCan,
  useUnsavedChanges,
} from "@auvo/core";

import { useCompose, usePartyDocuments, useRenderTemplate, useTemplates } from "./api";
import { applyTemplate, formatSize, type Preset, splitAddresses } from "./compose";

/** Eine Mail schreiben: neu, Antwort, Weiterleitung oder ein Entwurf. */
export function Composer({
  preset,
  onDone,
  onCancel,
}: {
  preset: Preset;
  /** id: gesendete Mail bzw. Entwurf, leer wenn die Kopie erst mit dem nächsten Abruf kommt */
  onDone: (action: "send" | "draft", id: string | null) => void;
  onCancel: () => void;
}) {
  const [to, setTo] = useState(preset.to);
  const [cc, setCc] = useState(preset.cc);
  const [bcc, setBcc] = useState(preset.bcc);
  const [showCopies, setShowCopies] = useState(!!(preset.cc || preset.bcc));
  const [subject, setSubject] = useState(preset.subject);
  const [body, setBody] = useState(preset.body);
  const [kept, setKept] = useState(preset.attachments);
  const [docs, setDocs] = useState<string[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const canTemplates = useCan("parties.mail");
  const canParties = useCan("parties.read");
  const templates = useTemplates(canTemplates ? preset.partyId : null);
  const render = useRenderTemplate();
  const documents = usePartyDocuments(canParties ? preset.partyId : null);
  const compose = useCompose();

  const available = (documents.data ?? []).filter((d) => d.filename);
  const chosen = available.filter((d) => docs.includes(d.id));
  const dirty =
    to !== preset.to ||
    cc !== preset.cc ||
    bcc !== preset.bcc ||
    subject !== preset.subject ||
    body !== preset.body ||
    kept.length !== preset.attachments.length ||
    docs.length > 0 ||
    files.length > 0;
  const { allowNext } = useUnsavedChanges(dirty);

  async function submit(action: "send" | "draft") {
    try {
      const saved = await compose.mutateAsync({
        data: {
          action,
          kind: preset.kind,
          original_id: preset.originalId,
          draft_id: preset.draftId,
          party_id: preset.partyId,
          to: splitAddresses(to),
          cc: splitAddresses(cc),
          bcc: splitAddresses(bcc),
          subject,
          body,
          attachment_ids: kept.map((a) => a.id),
          documents: chosen.map((d) => ({ kind: d.kind, id: d.id })),
        },
        files,
      });
      allowNext();
      onDone(action, saved.id);
    } catch {
      /* Fehler steht am Feld bzw. oben */
    }
  }

  async function insertTemplate(id: string) {
    if (!id || !preset.partyId) return;
    try {
      const r = await render.mutateAsync({ partyId: preset.partyId, templateId: id });
      setBody((text) => applyTemplate(text, preset.tail, r.body));
      if (!subject.trim()) setSubject(r.subject);
    } catch {
      /* Fehler steht oben */
    }
  }

  const add = (list: FileList | null) => list && setFiles((f) => [...f, ...Array.from(list)]);
  const err = compose.error instanceof ApiError ? compose.error : null;
  const fieldError = (name: string) =>
    err ? Object.entries(err.fields).find(([k]) => k === name || k.startsWith(`${name}.`))?.[1] : undefined;
  const general = compose.error && (!err || Object.keys(err.fields).length === 0) ? compose.error.message : null;

  const attached = [
    ...kept.map((a) => ({
      key: a.id,
      name: a.filename,
      size: a.size,
      remove: () => setKept((x) => x.filter((y) => y !== a)),
    })),
    ...chosen.map((d) => ({
      key: d.id,
      name: d.filename ?? "",
      size: d.size ?? 0,
      remove: () => setDocs((x) => x.filter((y) => y !== d.id)),
    })),
    ...files.map((f, i) => ({
      key: `${f.name}-${i}`,
      name: f.name,
      size: f.size,
      remove: () => setFiles((x) => x.filter((y) => y !== f)),
    })),
  ];

  return (
    <form
      noValidate
      className="flex flex-col gap-3"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        void submit("send");
      }}
      onDragOver={(e: DragEvent) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e: DragEvent) => {
        e.preventDefault();
        setDragging(false);
        add(e.dataTransfer.files);
      }}
    >
      <ErrorBox message={general ?? render.error?.message} />
      <Field label="An" hint="Mehrere mit Komma trennen" error={fieldError("to")}>
        {(id) => <Input id={id} value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@example.com" />}
      </Field>
      {showCopies ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Kopie (Cc)" error={fieldError("cc")}>
            {(id) => <Input id={id} value={cc} onChange={(e) => setCc(e.target.value)} />}
          </Field>
          <Field label="Blindkopie (Bcc)" hint="Sehen die anderen Empfänger nicht" error={fieldError("bcc")}>
            {(id) => <Input id={id} value={bcc} onChange={(e) => setBcc(e.target.value)} />}
          </Field>
        </div>
      ) : (
        <div>
          <Button variant="ghost" onClick={() => setShowCopies(true)}>Kopie oder Blindkopie hinzufügen</Button>
        </div>
      )}
      <Field label="Betreff" error={fieldError("subject")}>
        {(id) => <Input id={id} value={subject} onChange={(e) => setSubject(e.target.value)} />}
      </Field>
      {!!templates.data?.templates.length && (
        <Field label="Textvorlage" hint="Ersetzt den Text, Signatur und Zitat bleiben stehen">
          {(id) => (
            <Select id={id} value="" disabled={render.isPending} onChange={(e) => void insertTemplate(e.target.value)}>
              <option value="">Vorlage einsetzen …</option>
              {templates.data?.templates.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))}
            </Select>
          )}
        </Field>
      )}
      <Field label="Text" error={fieldError("body")}>
        {(id) => <Textarea id={id} rows={14} value={body} onChange={(e) => setBody(e.target.value)} />}
      </Field>

      <div className={`flex flex-col gap-3 border border-dashed p-3 ${dragging ? "border-accent bg-head" : "border-line"}`}>
        <div className="flex flex-wrap items-end gap-3">
          <Button onClick={() => fileInput.current?.click()}>
            <Paperclip size={15} aria-hidden="true" /> Datei anhängen
          </Button>
          <input
            ref={fileInput}
            type="file"
            multiple
            className="hidden"
            aria-label="Dateien auswählen"
            onChange={(e) => {
              add(e.target.files);
              e.target.value = "";
            }}
          />
          {available.length > 0 && (
            <div className="min-w-0 flex-[1_1_220px]">
              <Select
                aria-label="Beleg anhängen"
                value=""
                onChange={(e) => e.target.value && setDocs((x) => [...x, e.target.value])}
              >
                <option value="">Beleg anhängen …</option>
                {available
                  .filter((d) => !docs.includes(d.id))
                  .map((d) => (
                    <option key={d.id} value={d.id}>
                      {[d.label, d.number, d.day && `vom ${formatDate(d.day)}`, d.subtitle].filter(Boolean).join(" · ")}
                    </option>
                  ))}
              </Select>
            </div>
          )}
        </div>
        {attached.length > 0 && (
          <ul aria-label="Anhänge" className="m-0 flex list-none flex-col gap-1 p-0">
            {attached.map((a) => (
              <li key={a.key} className="flex items-center justify-between gap-2 text-[13px]">
                <span className="min-w-0 break-all">
                  {a.name} <span className="text-muted">({formatSize(a.size)})</span>
                </span>
                <IconButton label={`${a.name} entfernen`} onClick={a.remove}>
                  <X size={14} aria-hidden="true" />
                </IconButton>
              </li>
            ))}
          </ul>
        )}
        {fieldError("files") && <p role="alert" className="m-0 text-[12px] text-warn-text">{fieldError("files")}</p>}
      </div>

      <div className="flex flex-wrap justify-end gap-2">
        <Button onClick={onCancel}>Abbrechen</Button>
        <Button onClick={() => void submit("draft")} disabled={compose.isPending}>Entwurf speichern</Button>
        <Button type="submit" variant="primary" disabled={compose.isPending}>
          {compose.isPending ? "Bitte warten …" : "Senden"}
        </Button>
      </div>
    </form>
  );
}
