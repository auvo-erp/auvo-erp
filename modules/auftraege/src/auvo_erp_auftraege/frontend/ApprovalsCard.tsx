import { type FormEvent, useState } from "react";

import {
  ApiError,
  Badge,
  type BadgeTone,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  http,
  Input,
  orNull,
  Select,
  Textarea,
  useDialog,
  useMe,
} from "@auvo/core";

import {
  type Approval,
  type Approvals,
  type ApprovalStatus,
  type Order,
  type OrderFile,
  type PartyDetail,
  useApprovals,
  useAuftraegeMutation,
} from "./api";
import { splitAddresses } from "./SendCard";

const LABEL: Record<ApprovalStatus, string> = {
  waiting: "Freigabe offen",
  approved: "Freigegeben",
  changes: "Änderung nötig",
  withdrawn: "Zurückgezogen",
};
const TONE: Record<ApprovalStatus, BadgeTone> = { waiting: "info", approved: "good", changes: "warn", withdrawn: "cancelled" };
/** Was der Kunde im Portal sehen kann */
const SHOWABLE = ["application/pdf", "image/png", "image/jpeg"];

export function ApprovalBadge({ status }: { status: ApprovalStatus }) {
  return <Badge tone={TONE[status]}>{LABEL[status]}</Badge>;
}

type Props = { order: Order; party: PartyDetail | undefined; files: OrderFile[]; canWrite: boolean };

/** Freigabe: Dateien dem Kunden vorlegen, Antworten je Fassung. */
export function ApprovalsCard({ order, party, files, canWrite }: Props) {
  const approvals = useApprovals(order.id);
  const [form, setForm] = useState<"mail" | "answer" | null>(null);
  const open = canWrite && order.status !== "done" && order.status !== "cancelled";
  const data = approvals.data;
  if (!data) return approvals.error ? <ErrorBox message={approvals.error.message} /> : null;
  if (!open && data.items.length === 0) return null;
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle title={data.label} sub="Der Kunde sieht nur die gewählten Dateien. Freigegebene Dateien bleiben am Auftrag." />
      {open && !form && (
        <div className="flex flex-wrap items-center gap-2">
          {data.portal && (
            <Button variant="primary" disabled={files.length === 0} onClick={() => setForm("mail")}>
              Zur Freigabe senden
            </Button>
          )}
          <Button disabled={files.length === 0} onClick={() => setForm("answer")}>
            Freigabe eintragen
          </Button>
          <span className="text-[12.5px] text-muted">
            {files.length === 0
              ? "Zuerst oben eine Datei hochladen."
              : !data.portal && "Zum Senden das Modul Kundenportal einrichten."}
          </span>
        </div>
      )}
      {form && <NewVersion order={order} party={party} files={files} by={form} next={(data.items[0]?.version ?? 0) + 1} onClose={() => setForm(null)} />}
      {data.items.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {data.items.map((a, i) => (
            <Version key={a.id} approval={a} latest={i === 0} canAnswer={open} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function Version({ approval: a, latest, canAnswer }: { approval: Approval; latest: boolean; canAnswer: boolean }) {
  const dialog = useDialog();
  const [answering, setAnswering] = useState(false);
  const withdraw = useAuftraegeMutation(() => http.post<Approvals>(`/api/auftraege/approvals/${a.id}/withdraw`, {}));
  const answer = useAuftraegeMutation((body: AnswerBody) => http.post<Approvals>(`/api/auftraege/approvals/${a.id}/answer`, body));
  // eine nie beantwortete ältere Fassung ist nicht zurückgezogen, sondern ersetzt
  const replaced = !latest && a.status === "withdrawn";
  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="font-semibold">Fassung {a.version}</span>
        {!replaced && <ApprovalBadge status={a.status} />}
        {!latest && <Badge>Überholt</Badge>}
        <span className="text-[12.5px] text-muted">
          {a.sent_to ? `gesendet am ${formatDate(a.created_at)} an ${a.sent_to}` : `eingetragen am ${formatDate(a.created_at)}`}
          {a.sent_to && a.status === "waiting" && (a.opened_at ? `, geöffnet am ${formatDate(a.opened_at)}` : ", noch nicht geöffnet")}
        </span>
      </div>
      <span className="break-words text-muted">{a.files.map((f) => f.filename + (f.order_file_id ? "" : " (gelöscht)")).join(", ")}</span>
      {a.answered_at && (
        <span>
          {a.answered_name} am {formatDate(a.answered_at)}, {a.via_portal ? "im Kundenportal" : "von Hand eingetragen"}
        </span>
      )}
      {a.comment && <p className="m-0 border-l-2 border-line pl-3 break-words whitespace-pre-line">{a.comment}</p>}
      {canAnswer && a.status === "waiting" && !answering && (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setAnswering(true)}>Antwort eintragen</Button>
          <Button
            variant="ghost"
            disabled={withdraw.isPending}
            onClick={async () => {
              const yes = await dialog.confirm({
                title: `Fassung ${a.version} zurückziehen?`,
                message: "Der Link in der Mail öffnet dann nichts mehr.",
                confirmLabel: "Zurückziehen",
                danger: true,
              });
              if (yes) withdraw.mutate(undefined);
            }}
          >
            Zurückziehen
          </Button>
        </div>
      )}
      <ErrorBox message={withdraw.error?.message} />
      {answering && a.status === "waiting" && (
        <AnswerForm pending={answer.isPending} onSubmit={(body) => answer.mutateAsync(body)} onClose={() => setAnswering(false)} />
      )}
    </li>
  );
}

type AnswerBody = { status: "approved" | "changes"; name: string; comment: string | null };

function useErrors() {
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  /** Speichern; Fehler je Feld merken („mail.to.0“ steht bei „to“). */
  async function run(fn: () => Promise<unknown>): Promise<boolean> {
    setErrors({});
    setMessage(null);
    try {
      await fn();
      return true;
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      const fields: Record<string, string> = {};
      for (const [k, v] of Object.entries(err.fields)) fields[k.replace(/^(mail|answer)\./, "").split(".")[0]] = v;
      setErrors(fields);
      setMessage(err.message);
      return false;
    }
  }
  return { errors, message, run };
}

function AnswerFields({ value, errors, onChange }: { value: AnswerBody; errors: Record<string, string>; onChange: (v: AnswerBody) => void }) {
  return (
    <>
      <div className="grid items-start gap-3 md:grid-cols-2">
        <Field label="Antwort">
          {(id) => (
            <Select id={id} value={value.status} onChange={(e) => onChange({ ...value, status: e.target.value as AnswerBody["status"] })}>
              <option value="approved">Freigegeben</option>
              <option value="changes">Änderung nötig</option>
            </Select>
          )}
        </Field>
        <Field label="Wer hat geantwortet?" error={errors.name}>
          {(id) => <Input id={id} value={value.name} maxLength={120} onChange={(e) => onChange({ ...value, name: e.target.value })} />}
        </Field>
      </div>
      <Field label="Bemerkung" error={errors.comment} hint="z. B. am Telefon, per Mail vom 3. Mai">
        {(id) => <Textarea id={id} rows={2} value={value.comment ?? ""} maxLength={4000} onChange={(e) => onChange({ ...value, comment: e.target.value })} />}
      </Field>
    </>
  );
}

type AnswerFormProps = { pending: boolean; onSubmit: (body: AnswerBody) => Promise<unknown>; onClose: () => void };

function AnswerForm({ pending, onSubmit, onClose }: AnswerFormProps) {
  const [value, setValue] = useState<AnswerBody>({ status: "approved", name: "", comment: null });
  const { errors, message, run } = useErrors();
  return (
    <form
      noValidate
      className="flex flex-col gap-3 border border-line p-3.5"
      onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => onSubmit({ ...value, comment: orNull(value.comment ?? "") }))) onClose();
      }}
    >
      <AnswerFields value={value} errors={errors} onChange={setValue} />
      <ErrorBox message={message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={pending}>
          Eintragen
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

type NewProps = { order: Order; party: PartyDetail | undefined; files: OrderFile[]; by: "mail" | "answer"; next: number; onClose: () => void };

/** Neue Fassung: per Mail ans Portal oder mit einer Antwort, die schon da ist. */
function NewVersion({ order, party, files, by, next, onClose }: NewProps) {
  const me = useMe().data;
  const contact = party?.contacts.find((c) => c.id === order.contact_id);
  const usable = by === "mail" ? files.filter((f) => SHOWABLE.includes(f.content_type)) : files;
  // vorbelegt: was als „Freigabe“ abgelegt ist
  const [chosen, setChosen] = useState<string[]>(() => usable.filter((f) => f.kind === "approval").map((f) => f.id));
  const [note, setNote] = useState("");
  const [to, setTo] = useState(() => contact?.email ?? party?.email ?? "");
  const [cc, setCc] = useState("");
  const [bccMe, setBccMe] = useState(true);
  const [subject, setSubject] = useState(() => `Bitte freigeben: ${order.subject ?? "Ihre Dateien"}${order.number ? ` (Auftrag ${order.number})` : ""}`);
  const [body, setBody] = useState(
    () =>
      `Guten Tag,\n\nbitte prüfen Sie ${next > 1 ? "die geänderten" : "die"} Dateien und geben Sie sie frei, oder schreiben Sie uns, was wir ändern sollen:\n\n{link}\n\nWir beginnen erst nach Ihrer Freigabe.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`,
  );
  const [answer, setAnswer] = useState<AnswerBody>({ status: "approved", name: contact ? [contact.first_name, contact.last_name].filter(Boolean).join(" ") : "", comment: null });
  const { errors, message, run } = useErrors();
  const save = useAuftraegeMutation((data: unknown) => http.post<Approvals>(`/api/auftraege/orders/${order.id}/approvals`, data));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const extra =
      by === "mail"
        ? { message: orNull(note), mail: { to: splitAddresses(to), cc: splitAddresses(cc), bcc_me: bccMe, subject, body } }
        : { answer: { ...answer, comment: orNull(answer.comment ?? "") } };
    if (await run(() => save.mutateAsync({ file_ids: files.filter((f) => chosen.includes(f.id)).map((f) => f.id), ...extra }))) onClose();
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-3 border border-line p-3.5">
      <fieldset className="m-0 flex flex-col gap-1.5 border-0 p-0">
        <legend className="mb-1.5 p-0 font-semibold">
          {by === "mail" ? "Welche Dateien soll der Kunde freigeben?" : "Welche Dateien sind gemeint?"}
        </legend>
        {usable.map((f) => (
          <Checkbox
            key={f.id}
            label={f.filename}
            checked={chosen.includes(f.id)}
            onChange={(e) => setChosen(e.target.checked ? [...chosen, f.id] : chosen.filter((x) => x !== f.id))}
          />
        ))}
        {usable.length < files.length && (
          <span className="text-[12.5px] text-muted">Im Portal gehen nur PDF, PNG und JPEG. Andere Dateien bitte als PDF hochladen.</span>
        )}
      </fieldset>
      {by === "answer" ? (
        <AnswerFields value={answer} errors={errors} onChange={setAnswer} />
      ) : (
        <>
          <Field label="Hinweis im Portal" error={errors.message} hint="steht über den Dateien, z. B. worauf der Kunde achten soll">
            {(id) => <Textarea id={id} rows={2} value={note} maxLength={4000} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          <div className="grid items-start gap-3 md:grid-cols-2">
            <Field label="An" error={errors.to} hint="mehrere mit Komma trennen">
              {(id) => <Input id={id} type="email" multiple value={to} onChange={(e) => setTo(e.target.value)} />}
            </Field>
            <Field label="Kopie (CC)" error={errors.cc} hint="kann über den Link ebenfalls freigeben">
              {(id) => <Input id={id} type="email" multiple value={cc} onChange={(e) => setCc(e.target.value)} />}
            </Field>
          </div>
          <Checkbox label="Blindkopie an mich" checked={bccMe} onChange={(e) => setBccMe(e.target.checked)} />
          <Field label="Betreff" error={errors.subject}>
            {(id) => <Input id={id} value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} />}
          </Field>
          <Field label="Text" error={errors.body} hint="{link} wird durch die Adresse im Portal ersetzt">
            {(id) => <Textarea id={id} rows={10} value={body} onChange={(e) => setBody(e.target.value)} />}
          </Field>
        </>
      )}
      <ErrorBox message={errors.file_ids ?? message} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={save.isPending || chosen.length === 0}>
          {by === "mail" ? "Senden" : "Eintragen"}
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
