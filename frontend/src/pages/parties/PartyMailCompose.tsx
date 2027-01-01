import { useQuery } from "@tanstack/react-query";
import { Paperclip, Send, X } from "lucide-react";
import { type DragEvent, type FormEvent, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useCan } from "../../api/auth";
import { ApiError } from "../../api/http";
import { letterPdf, useLetters } from "../../api/letters";
import { partyList, type Party, useParty } from "../../api/parties";
import { type MailOptions, useMailOptions, useRenderTemplate, useSendPartyMail } from "../../api/partyMail";
import { Button, Checkbox, ErrorBox, Field, Input, Select, Textarea } from "../../components/form";
import { Card } from "../../components/ui";

const MB = 1024 * 1024;

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < MB) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / MB).toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;
}

function splitAddresses(value: string): string[] {
  return value
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** Vorbelegung aus einem Brief der Akte (`?brief=<id>`): PDF als Anhang, Betreff, Ansprechpartner. */
export type MailPreset = { file: File; subject: string; contactId: string | null };

export function PartyMailCompose() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const letterId = params.get("brief");
  const party = useParty(id);
  const options = useMailOptions(id);
  const letters = useLetters(id);
  const letter = letterId ? letters.data?.find((l) => l.id === letterId) : undefined;
  const pdf = useQuery({
    queryKey: ["letter-pdf", id, letterId],
    queryFn: () => letterPdf(id, letterId ?? ""),
    enabled: !!letter,
    staleTime: Infinity,
  });

  if (party.isLoading || options.isLoading || (letterId && (letters.isLoading || pdf.isLoading)))
    return <p className="text-muted">Lädt …</p>;
  if (party.isError || !party.data) return <ErrorBox message={party.error?.message ?? "Nicht gefunden"} />;
  if (options.isError || !options.data) return <ErrorBox message={options.error?.message} />;
  if (letterId && !letter) return <ErrorBox message={letters.error?.message ?? "Brief nicht gefunden"} />;
  if (letterId && (pdf.isError || !pdf.data)) return <ErrorBox message={pdf.error?.message ?? "Brief nicht geladen"} />;
  const preset: MailPreset | null =
    letter && pdf.data
      ? {
          file: new File([pdf.data], letter.filename, { type: "application/pdf" }),
          subject: letter.subject,
          contactId: letter.contact_id,
        }
      : null;
  // Formular erst mit geladenen Daten, damit die Vorbelegung ohne Effekt auskommt
  return <Composer key={`${id}-${letterId ?? ""}`} p={party.data} o={options.data} preset={preset} />;
}

/** Vorbelegung: Ansprechpartner des Briefs, sonst erster Ansprechpartner mit Adresse (sonst Firmenadresse). */
function firstRecipient(o: MailOptions, contactId?: string | null) {
  return (
    (contactId ? o.recipients.find((r) => r.contact_id === contactId) : undefined) ??
    o.recipients.find((r) => r.contact_id) ??
    o.recipients[0]
  );
}

function Composer({ p, o, preset = null }: { p: Party; o: MailOptions; preset?: MailPreset | null }) {
  const id = p.id;
  const render = useRenderTemplate(id);
  const send = useSendPartyMail(id);
  const canManageMail = useCan("mail.manage");
  const navigate = useNavigate();
  const fileInput = useRef<HTMLInputElement>(null);

  const [selected, setSelected] = useState<string[]>(() => {
    const first = firstRecipient(o, preset?.contactId);
    return first ? [first.email] : [];
  });
  const [extraTo, setExtraTo] = useState("");
  const [cc, setCc] = useState("");
  const [purpose, setPurpose] = useState(
    o.accounts.find((a) => a.purpose === "general")?.purpose ?? o.accounts[0]?.purpose ?? "",
  );
  const [contactId, setContactId] = useState(firstRecipient(o, preset?.contactId)?.contact_id ?? "");
  const [templateId, setTemplateId] = useState("");
  const [subject, setSubject] = useState(preset?.subject ?? "");
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<File[]>(preset ? [preset.file] : []);
  const [bccMe, setBccMe] = useState(true);
  const [dragging, setDragging] = useState(false);
  const err = send.error instanceof ApiError ? send.error : null;
  const contacts = p.contacts.filter((c) => c.last_name);
  const total = files.reduce((s, f) => s + f.size, 0);
  const tooBig = total > o.max_attachments_mb * MB;

  async function applyTemplate(tid: string, cid: string) {
    if (!tid) return;
    if ((subject.trim() || body.trim()) && !confirm("Betreff und Text durch die Vorlage ersetzen?")) return;
    try {
      const r = await render.mutateAsync({ template_id: tid, contact_id: cid || null });
      setSubject(r.subject);
      setBody(r.body);
      if (o?.accounts.some((a) => a.purpose === r.purpose)) setPurpose(r.purpose);
    } catch {
      /* angezeigt über render.error */
    }
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    setFiles((prev) => [...prev, ...Array.from(list)]);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    addFiles(e.dataTransfer.files);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await send.mutateAsync({
        data: {
          to: [...selected, ...splitAddresses(extraTo)],
          cc: splitAddresses(cc),
          subject: subject.trim(),
          body,
          purpose,
          contact_id: contactId || null,
          bcc_me: bccMe,
        },
        files,
      });
      navigate(`/kunden/${id}?tab=correspondence`, { state: { mailSent: true } });
    } catch {
      /* angezeigt über err */
    }
  }

  const toError = err && Object.entries(err.fields).find(([k]) => k === "to" || k.startsWith("to."))?.[1];
  const ccError = err && Object.entries(err.fields).find(([k]) => k.startsWith("cc"))?.[1];
  const fileError = err && Object.entries(err.fields).find(([k]) => k.startsWith("files"))?.[1];

  return (
    <div className="flex max-w-[900px] flex-col gap-4">
      <div className="text-[12.5px] text-muted">
        <Link to={partyList(p).to} className="text-muted no-underline hover:text-text">
          {partyList(p).label}
        </Link>{" "}
        /{" "}
        <Link to={`/kunden/${id}`} className="text-muted no-underline hover:text-text">
          {p.display_name}
        </Link>{" "}
        / E-Mail schreiben
      </div>
      <h1 className="m-0 text-xl font-semibold tracking-tight">E-Mail an {p.display_name}</h1>

      {o.accounts.length === 0 ? (
        <Card>
          <p className="m-0 text-warn-text">
            Es ist noch kein Mailkonto für Kundenmails eingerichtet (Allgemein, Angebote oder Rechnungen).
          </p>
          {canManageMail && (
            <p className="mb-0">
              <Link to="/system/email" className="text-blue">
                Mailkonto einrichten
              </Link>
            </p>
          )}
        </Card>
      ) : (
        <Card>
          {p.no_marketing && (
            <p role="status" className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
              Werbesperre: Schreib nur zu laufenden Angeboten, Aufträgen und Rechnungen, keine Werbung.
            </p>
          )}
          <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
            <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : render.error?.message} />

            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Vorlage" hint={o.templates.length ? undefined : "Vorlagen unter System → E-Mail"}>
                {(fid) => (
                  <Select
                    id={fid}
                    value={templateId}
                    disabled={!o.templates.length || render.isPending}
                    onChange={(e) => {
                      setTemplateId(e.target.value);
                      applyTemplate(e.target.value, contactId);
                    }}
                  >
                    <option value="">Ohne Vorlage</option>
                    {o.templates.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Ansprechpartner" hint="Für Anrede und Zuordnung">
                {(fid) => (
                  <Select
                    id={fid}
                    value={contactId}
                    onChange={(e) => {
                      setContactId(e.target.value);
                      applyTemplate(templateId, e.target.value);
                    }}
                  >
                    <option value="">{p.kind === "company" ? "Keiner (Damen und Herren)" : "–"}</option>
                    {contacts.map((c) => (
                      <option key={c.id} value={c.id}>
                        {[c.first_name, c.last_name].filter(Boolean).join(" ")}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Senden über" error={err?.fields.purpose}>
                {(fid) => (
                  <Select id={fid} value={purpose} onChange={(e) => setPurpose(e.target.value)}>
                    {o.accounts.map((a) => (
                      <option key={a.purpose} value={a.purpose}>
                        {a.label} ({a.from_address})
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </div>

            <fieldset className="m-0 flex flex-col gap-2 border-0 p-0">
              <legend className="mb-1.5 text-[12.5px] font-semibold text-muted">An</legend>
              {o.recipients.length === 0 && (
                <p className="m-0 text-[12.5px] text-muted">Beim Kunden ist keine E-Mail-Adresse hinterlegt.</p>
              )}
              {o.recipients.map((r) => (
                <Checkbox
                  key={r.email}
                  label={`${r.label} <${r.email}>`}
                  checked={selected.includes(r.email)}
                  onChange={(e) =>
                    setSelected((s) => (e.target.checked ? [...s, r.email] : s.filter((x) => x !== r.email)))
                  }
                />
              ))}
              <Field label="Weitere Empfänger" hint="Mehrere mit Komma trennen" error={toError ?? undefined}>
                {(fid) => <Input id={fid} value={extraTo} onChange={(e) => setExtraTo(e.target.value)} />}
              </Field>
            </fieldset>
            <Field label="Kopie (CC)" hint="Mehrere mit Komma trennen" error={ccError ?? undefined}>
              {(fid) => <Input id={fid} value={cc} onChange={(e) => setCc(e.target.value)} />}
            </Field>

            <Field label="Betreff *" error={err?.fields.subject}>
              {(fid) => <Input id={fid} value={subject} onChange={(e) => setSubject(e.target.value)} />}
            </Field>
            <Field label="Text *" error={err?.fields.body} hint="Die Signatur des Mailkontos wird automatisch angehängt.">
              {(fid) => <Textarea id={fid} rows={14} value={body} onChange={(e) => setBody(e.target.value)} />}
            </Field>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              className={`flex flex-col gap-2 border border-dashed p-3.5 ${dragging ? "border-accent bg-head" : "border-line"}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[12.5px] text-muted">
                  Anhänge hierher ziehen oder auswählen (zusammen höchstens {o.max_attachments_mb} MB)
                </span>
                <Button variant="secondary" onClick={() => fileInput.current?.click()}>
                  <Paperclip size={15} aria-hidden="true" /> Dateien auswählen
                </Button>
                <input
                  ref={fileInput}
                  type="file"
                  multiple
                  className="hidden"
                  aria-label="Anhänge auswählen"
                  onChange={(e) => {
                    addFiles(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>
              {files.length > 0 && (
                <ul className="m-0 flex list-none flex-col gap-1 p-0">
                  {files.map((f, i) => (
                    <li key={`${f.name}-${i}`} className="flex items-center justify-between gap-2 text-[13px]">
                      <span className="min-w-0 break-all">
                        {f.name} <span className="text-muted">({formatSize(f.size)})</span>
                      </span>
                      <Button
                        variant="ghost"
                        aria-label={`Anhang ${f.name} entfernen`}
                        onClick={() => setFiles((list) => list.filter((_, j) => j !== i))}
                      >
                        <X size={14} aria-hidden="true" />
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
              {tooBig && (
                <span className="text-[12px] text-warn-text">
                  Zusammen {formatSize(total)}, erlaubt sind {o.max_attachments_mb} MB.
                </span>
              )}
              {fileError && <span className="text-[12px] text-warn-text">{fileError}</span>}
            </div>

            <Checkbox
              label={`Blindkopie an mich (${o.my_email})`}
              checked={bccMe}
              onChange={(e) => setBccMe(e.target.checked)}
            />

            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => navigate(`/kunden/${id}`)}>
                Abbrechen
              </Button>
              <Button
                variant="primary"
                type="submit"
                disabled={
                  send.isPending || tooBig || !subject.trim() || !body.trim() || (!selected.length && !extraTo.trim())
                }
              >
                <Send size={15} aria-hidden="true" /> {send.isPending ? "Wird übertragen …" : "Senden"}
              </Button>
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
