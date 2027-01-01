import { Eye, FileText } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { useCan } from "../../api/auth";
import { ApiError, saveBlob } from "../../api/http";
import { previewLetter, today, useCreateLetter, useLetterTemplates, useRenderLetterTemplate } from "../../api/letters";
import { partyList, type Party, useParty } from "../../api/parties";
import { Button, ErrorBox, Field, Input, Select, Textarea } from "../../components/form";
import { Card } from "../../components/ui";

/** Brief an den Kunden schreiben: Vorlage, Ansprechpartner, Betreff und Text; Vorschau als PDF. */
export function LetterCompose() {
  const { id = "" } = useParams();
  const party = useParty(id);
  if (party.isLoading) return <p className="text-muted">Lädt …</p>;
  if (party.isError || !party.data) return <ErrorBox message={party.error?.message ?? "Nicht gefunden"} />;
  return <Composer key={id} p={party.data} />;
}

function Composer({ p }: { p: Party }) {
  const navigate = useNavigate();
  const canLetter = useCan("parties.letter");
  const templates = useLetterTemplates(false, canLetter);
  const render = useRenderLetterTemplate(p.id);
  const create = useCreateLetter(p.id);
  const contacts = p.contacts.filter((c) => c.last_name);

  const [contactId, setContactId] = useState(() => contacts.find((c) => c.is_primary)?.id ?? contacts[0]?.id ?? "");
  const [templateId, setTemplateId] = useState("");
  const [letterDate, setLetterDate] = useState(today());
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const err = create.error instanceof ApiError ? create.error : null;

  const input = () => ({ contact_id: contactId || null, letter_date: letterDate, subject: subject.trim(), body });

  async function applyTemplate(tid: string, cid: string) {
    if (!tid) return;
    if ((subject.trim() || body.trim()) && !confirm("Betreff und Text durch die Vorlage ersetzen?")) return;
    try {
      const r = await render.mutateAsync({ template_id: tid, contact_id: cid || null });
      setSubject(r.subject);
      setBody(r.body);
    } catch {
      /* angezeigt über render.error */
    }
  }

  async function preview() {
    setPreviewError(null);
    setPreviewing(true);
    try {
      saveBlob(await previewLetter(p.id, input()), "Vorschau Brief.pdf");
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : "Vorschau fehlgeschlagen");
    } finally {
      setPreviewing(false);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await create.mutateAsync(input());
      navigate(`/kunden/${p.id}?tab=correspondence`, { state: { letterCreated: true } });
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <div className="flex max-w-[860px] flex-col gap-4">
      <div className="text-[12.5px] text-muted">
        <Link to={partyList(p).to} className="text-muted no-underline hover:text-text">
          {partyList(p).label}
        </Link>{" "}
        /{" "}
        <Link to={`/kunden/${p.id}`} className="text-muted no-underline hover:text-text">
          {p.display_name}
        </Link>{" "}
        / Brief schreiben
      </div>
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Brief an {p.display_name}</h1>
        <p className="m-0 mt-1 text-muted">
          Anschrift, Anrede, Grußformel und Absender setzt die Dokumentvorlage „Brief an Kunden“. Der Brief wird beim
          Erstellen als PDF in der Akte abgelegt und lässt sich danach nicht mehr ändern.
        </p>
      </div>
      <Card>
        <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
          <ErrorBox message={(err && Object.keys(err.fields).length === 0 ? err.message : null) ?? render.error?.message ?? previewError} />
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Ansprechpartner" error={err?.fields.contact_id}>
              {(fid) => (
                <Select
                  id={fid}
                  value={contactId}
                  onChange={(e) => {
                    setContactId(e.target.value);
                    void applyTemplate(templateId, e.target.value);
                  }}
                >
                  <option value="">{p.kind === "company" ? "ohne (an die Firma)" : "ohne"}</option>
                  {contacts.map((c) => (
                    <option key={c.id} value={c.id}>
                      {[c.first_name, c.last_name].filter(Boolean).join(" ")}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Vorlage" hint={templates.data?.length === 0 ? "Vorlagen unter System → Firma & Belege" : undefined}>
              {(fid) => (
                <Select
                  id={fid}
                  value={templateId}
                  onChange={(e) => {
                    setTemplateId(e.target.value);
                    void applyTemplate(e.target.value, contactId);
                  }}
                >
                  <option value="">ohne Vorlage</option>
                  {templates.data?.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Datum *" error={err?.fields.letter_date}>
              {(fid) => <Input id={fid} type="date" value={letterDate} onChange={(e) => setLetterDate(e.target.value)} />}
            </Field>
          </div>
          <Field label="Betreff *" error={err?.fields.subject}>
            {(fid) => <Input id={fid} value={subject} maxLength={255} onChange={(e) => setSubject(e.target.value)} />}
          </Field>
          <Field label="Text *" error={err?.fields.body} hint="ohne Anrede und Grußformel; Leerzeile = neuer Absatz">
            {(fid) => <Textarea id={fid} rows={14} value={body} onChange={(e) => setBody(e.target.value)} />}
          </Field>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => navigate(`/kunden/${p.id}`)}>
              Abbrechen
            </Button>
            <Button variant="secondary" disabled={previewing || !subject.trim() || !body.trim() || !letterDate} onClick={preview}>
              <Eye size={15} aria-hidden="true" /> {previewing ? "Erzeugt …" : "Vorschau (PDF)"}
            </Button>
            <Button variant="primary" type="submit" disabled={create.isPending || !subject.trim() || !body.trim() || !letterDate}>
              <FileText size={15} aria-hidden="true" /> {create.isPending ? "Erstellt …" : "Brief erstellen"}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
