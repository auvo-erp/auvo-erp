import { Check, Download, ListTodo, MegaphoneOff, Plus, RotateCcw, Trash2, Upload } from "lucide-react";
import { type ChangeEvent, type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { can, useCan, useMe } from "../../api/auth";
import { ApiError, saveBlob } from "../../api/http";
import {
  checkErasures,
  type Erasure,
  type ErasureKind,
  type ErasureRef,
  type PrivacyRequest,
  type PrivacySettings,
  type SettingsInput,
  REQUEST_LABEL,
  type RequestKind,
  useBlockMarketing,
  useCreateRequest,
  useCreateTask,
  useDeleteRequest,
  useErasures,
  useLocked,
  usePrivacySettings,
  useRequests,
  useSaveSettings,
  useUnlock,
  useUpdatePlaces,
  useUpdateRequest,
} from "../../api/privacy";
import { useDialog } from "../../components/dialog";
import { Badge } from "../../components/feedback";
import { Button, Checkbox, ErrorBox, Field, Input, orNull, Select, Textarea } from "../../components/form";
import { PartyPicker } from "../../components/PartyPicker";
import { Card, CardTitle, IconButton, TAB_BAR, tabStyle } from "../../components/ui";
import { formatDate } from "../../lines/calc";
import { Cleanup } from "./Cleanup";
import { PeriodsTab, RegisterTab } from "./Periods";

const TABS = [
  { key: "anfragen", label: "Anfragen" },
  { key: "aufraeumen", label: "Aufräumen" },
  { key: "gesperrt", label: "Gesperrte Kunden" },
  { key: "loeschliste", label: "Löschliste" },
  { key: "fristen", label: "Fristen" },
  { key: "verzeichnis", label: "Verzeichnis" },
  { key: "angaben", label: "Angaben" },
] as const;

const KIND_LABEL: Record<ErasureKind, string> = {
  deleted: "gelöscht",
  locked: "gesperrt",
  contact: "Ansprechpartner gelöscht",
  documents: "alte Belege gelöscht",
};

/** Heute als JJJJ-MM-TT in der Zeitzone des Browsers. */
export function today(now = new Date()): string {
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
}

export function PrivacyCenter() {
  const [params] = useSearchParams();
  const allowed = useCan("privacy.manage");
  const tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "anfragen";
  if (!allowed) return <ErrorBox message="Für diese Seite fehlt dir das Recht „Auskunft geben, Kunden löschen und sperren“." />;
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Datenschutz</h1>
        <p className="mt-1 mb-0 text-muted">
          Anfragen von Kunden bearbeiten, Auskunft geben und Daten löschen. Auskunft und Löschung findest du auch in der
          Kundenakte.
        </p>
      </div>
      <nav aria-label="Bereiche des Datenschutzes" className={TAB_BAR}>
        {TABS.map((t) => (
          <Link key={t.key} to={`?tab=${t.key}`} replace aria-current={t.key === tab ? "page" : undefined} className={tabStyle(t.key === tab)}>
            {t.label}
          </Link>
        ))}
      </nav>
      {tab === "anfragen" && <Requests />}
      {tab === "aufraeumen" && <Cleanup />}
      {tab === "gesperrt" && <Locked />}
      {tab === "loeschliste" && <Erasures />}
      {tab === "fristen" && <PeriodsTab />}
      {tab === "verzeichnis" && <RegisterTab />}
      {tab === "angaben" && <SettingsTab />}
    </div>
  );
}

// ---------- Anfragen ----------

function Requests() {
  const { data, error } = useRequests();
  const [adding, setAdding] = useState(false);
  const open = data?.filter((r) => !r.done_on) ?? [];
  const done = data?.filter((r) => r.done_on) ?? [];
  return (
    <>
      <ErrorBox message={error?.message} />
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <CardTitle title="Offene Anfragen" sub="Antworten musst du in der Regel innerhalb eines Monats nach Eingang." />
          <Button variant={adding ? "ghost" : "primary"} aria-expanded={adding} onClick={() => setAdding(!adding)}>
            <Plus size={15} aria-hidden="true" /> Anfrage erfassen
          </Button>
        </div>
        {adding && <RequestForm onClose={() => setAdding(false)} />}
        {data && open.length === 0 && !adding && <p className="mt-3 mb-0 text-muted">Keine offenen Anfragen.</p>}
        <ul className="m-0 mt-2 list-none p-0">
          {open.map((r) => (
            <RequestRow key={r.id} request={r} />
          ))}
        </ul>
      </Card>
      {done.length > 0 && (
        <Card>
          <CardTitle title="Erledigt" />
          <ul className="m-0 mt-2 list-none p-0">
            {done.map((r) => (
              <RequestRow key={r.id} request={r} />
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

function RequestForm({ onClose }: { onClose: () => void }) {
  const create = useCreateRequest();
  const [kind, setKind] = useState<RequestKind>("access");
  const [party, setParty] = useState<{ id: string; display_name: string; number?: string } | null>(null);
  const [requester, setRequester] = useState("");
  const [received, setReceived] = useState(today);
  const [note, setNote] = useState("");

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate(
      { kind, party_id: party?.id ?? null, requester: orNull(requester), received_on: received, note: orNull(note) },
      { onSuccess: onClose },
    );
  }

  return (
    <form onSubmit={submit} className="mt-3 flex flex-col gap-3 border-t border-line-soft pt-3">
      <ErrorBox message={create.error?.message} />
      <div className="grid items-start gap-3 sm:grid-cols-2">
        <Field label="Worum geht es?">
          {(id) => (
            <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as RequestKind)}>
              {Object.entries(REQUEST_LABEL).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Eingegangen am">
          {(id) => <Input id={id} type="date" required value={received} max={today()} onChange={(e) => setReceived(e.target.value)} />}
        </Field>
        <PartyPicker label="Kunde" value={party} onChange={setParty} hint="Leer lassen, wenn die Person kein Kunde ist" />
        <Field label="Wer hat gefragt?" hint="z. B. Name des Ansprechpartners">
          {(id) => <Input id={id} value={requester} maxLength={200} onChange={(e) => setRequester(e.target.value)} />}
        </Field>
        <Field label="Notiz" className="sm:col-span-2">
          {(id) => <Textarea id={id} value={note} maxLength={5000} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </div>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="primary" type="submit" disabled={create.isPending || !received || (!party && !requester.trim())}>
          Speichern
        </Button>
      </div>
    </form>
  );
}

function RequestRow({ request: r }: { request: PrivacyRequest }) {
  const update = useUpdateRequest();
  const remove = useDeleteRequest();
  const task = useCreateTask();
  const block = useBlockMarketing();
  const dialog = useDialog();
  const me = useMe().data;
  const late = !r.done_on && r.due_on < today();
  const withTasks = !!me?.modules?.includes("aufgaben") && can(me, "aufgaben.write");
  const who = r.party_name ?? r.requester;

  async function finish() {
    const result = await dialog.prompt({
      title: "Anfrage erledigt",
      label: "Was hast du geantwortet?",
      initial: r.kind === "access" ? "Auskunft geschickt" : "",
      maxLength: 200,
      confirmLabel: "Erledigt",
    });
    if (result !== null) update.mutate({ id: r.id, done: true, result });
  }

  return (
    <li className="flex flex-col gap-1.5 border-b border-line-soft py-3 last:border-0">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="info">{REQUEST_LABEL[r.kind]}</Badge>
        {r.party_id ? (
          <Link to={`/kunden/${r.party_id}/datenschutz?tab=${r.kind === "erasure" ? "loeschen" : "auskunft"}`} className="font-semibold text-accent">
            {r.party_name}
          </Link>
        ) : (
          <span className="font-semibold">{r.requester ?? "Kunde gelöscht"}</span>
        )}
        {r.party_name && r.requester && <span className="text-muted">{r.requester}</span>}
        {late && <Badge tone="warn">Frist abgelaufen</Badge>}
      </div>
      <div className="text-[12.5px] text-muted">
        Eingegangen am {formatDate(r.received_on)},{" "}
        {r.done_on ? `erledigt am ${formatDate(r.done_on)}` : `Antwort bis ${formatDate(r.due_on)}`}
        {r.result && `: ${r.result}`}
      </div>
      {r.note && <p className="m-0 whitespace-pre-line text-soft">{r.note}</p>}
      <ErrorBox message={update.error?.message ?? remove.error?.message ?? task.error?.message ?? block.error?.message} />
      <div className="flex flex-wrap items-center gap-2">
        {r.done_on ? (
          <Button variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ id: r.id, done: false })}>
            <RotateCcw size={15} aria-hidden="true" /> Wieder öffnen
          </Button>
        ) : (
          <>
            <Button disabled={update.isPending} onClick={finish}>
              <Check size={15} aria-hidden="true" /> Erledigt
            </Button>
            {r.kind === "objection" && r.party_id && can(me, "parties.write") && (
              <Button variant="ghost" disabled={block.isPending || block.isSuccess} onClick={() => block.mutate(r.party_id!)}>
                <MegaphoneOff size={15} aria-hidden="true" /> {block.isSuccess ? "Werbesperre gesetzt" : "Werbesperre setzen"}
              </Button>
            )}
            {withTasks && (
              <Button
                variant="ghost"
                disabled={task.isPending || task.isSuccess}
                onClick={() =>
                  task.mutate({
                    title: `Datenschutzanfrage beantworten${who ? `: ${who}` : ""}`.slice(0, 200),
                    due: r.due_on,
                    party_id: r.party_id,
                  })
                }
              >
                <ListTodo size={15} aria-hidden="true" /> {task.isSuccess ? "Aufgabe angelegt" : "Aufgabe anlegen"}
              </Button>
            )}
          </>
        )}
        <IconButton
          label="Anfrage löschen"
          onClick={async () => {
            if (await dialog.confirm({ title: "Anfrage löschen?", message: "Damit fehlt auch der Nachweis, dass du geantwortet hast.", confirmLabel: "Löschen", danger: true }))
              remove.mutate(r.id);
          }}
        >
          <Trash2 size={15} />
        </IconButton>
      </div>
    </li>
  );
}

// ---------- Gesperrte Kunden ----------

function Locked() {
  const { data, error } = useLocked();
  const unlock = useUnlock();
  const dialog = useDialog();
  return (
    <Card>
      <CardTitle
        title="Gesperrte Kunden"
        sub="Nur noch gespeichert, weil Belege aufbewahrt werden müssen. Ist die Frist vorbei, erscheinen sie unter „Aufräumen“ und du kannst sie endgültig löschen."
      />
      <div className="mt-3 empty:hidden">
        <ErrorBox message={error?.message ?? unlock.error?.message} />
      </div>
      {data?.length === 0 && <p className="mt-3 mb-0 text-muted">Kein Kunde ist gesperrt.</p>}
      <ul className="m-0 mt-2 list-none p-0">
        {data?.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft py-2.5 last:border-0">
            <span>
              <span className="mr-2 font-mono text-[12.5px] text-muted">{p.number}</span>
              <Link to={`/kunden/${p.id}/datenschutz?tab=loeschen`} className="font-semibold text-accent">
                {p.display_name}
              </Link>
            </span>
            <span className="flex flex-wrap items-center gap-2">
              {p.locked_until && (
                <Badge tone={p.locked_until < today() ? "warn" : "neutral"}>
                  {p.locked_until < today() ? "Frist abgelaufen am" : "bis"} {formatDate(p.locked_until)}
                </Badge>
              )}
              <Button
                variant="ghost"
                disabled={unlock.isPending}
                onClick={async () => {
                  const ok = await dialog.confirm({
                    title: "Sperre aufheben?",
                    message: "Zum Beispiel, wenn der Kunde wieder bei dir bestellt. Gelöschte Angaben kommen nicht zurück.",
                    confirmLabel: "Aufheben",
                  });
                  if (ok) unlock.mutate(p.id);
                }}
              >
                Aufheben
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

// ---------- Löschliste ----------

/** Liste aus einer Datei; null, wenn es keine Löschliste ist. */
export function parseErasures(text: string): ErasureRef[] | null {
  try {
    const list = (JSON.parse(text) as { erasures?: Partial<Erasure>[] }).erasures;
    if (!Array.isArray(list) || list.some((e) => !e.party_id || !e.kind || !(e.kind in KIND_LABEL))) return null;
    return list.map((e) => ({
      kind: e.kind!,
      party_id: e.party_id!,
      contact_id: e.contact_id ?? null,
      party_number: e.party_number ?? "",
    }));
  } catch {
    return null;
  }
}

function Erasures() {
  const { data, error } = useErasures();
  const places = useUpdatePlaces();
  const [check, setCheck] = useState<{ again?: ErasureRef[]; total?: number; error?: string } | null>(null);

  async function load(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const list = parseErasures(await file.text());
    if (!list) return setCheck({ error: "Das ist keine Löschliste aus dem ERP." });
    try {
      setCheck({ again: await checkErasures(list), total: list.length });
    } catch (err) {
      setCheck({ error: (err as Error).message });
    }
  }

  return (
    <>
      <Card>
        <CardTitle
          title="Nach dem Einspielen einer Sicherung"
          sub="In älteren Sicherungen stehen gelöschte Kunden noch drin. Lade die Liste nach jeder Löschung herunter und bewahre sie außerhalb der Sicherung auf; sie enthält keine Namen. Nach dem Einspielen zeigt dir die Prüfung, wen du noch einmal löschen musst."
        />
        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            disabled={!data?.length}
            onClick={() =>
              saveBlob(new Blob([JSON.stringify({ erasures: data }, null, 2)], { type: "application/json" }), `Löschliste ${today()}.json`)
            }
          >
            <Download size={15} aria-hidden="true" /> Liste herunterladen
          </Button>
          <label className="inline-flex cursor-pointer items-center gap-1.5 border border-line px-3.5 py-2 text-[13px] font-semibold text-muted focus-within:outline-2 focus-within:outline-accent hover:text-text">
            <Upload size={15} aria-hidden="true" /> Liste prüfen
            <input type="file" accept="application/json,.json" className="sr-only" onChange={load} />
          </label>
        </div>
        {check?.error && (
          <div className="mt-3">
            <ErrorBox message={check.error} />
          </div>
        )}
        {check?.again && (
          <div role="status" className="mt-3">
            {check.again.length === 0 ? (
              <p className="m-0 text-good-text">Alles in Ordnung: Keiner der {check.total} Einträge ist wieder da.</p>
            ) : (
              <>
                <p className="m-0 text-warn-text">Wieder da und noch einmal zu löschen:</p>
                <ul className="m-0 list-disc pl-5">
                  {check.again.map((e) => (
                    <li key={e.contact_id ?? e.party_id}>
                      <Link to={`/kunden/${e.party_id}/datenschutz?tab=${e.kind === "contact" ? "ansprechpartner" : "loeschen"}`} className="text-accent underline">
                        Kunde {e.party_number}
                      </Link>{" "}
                      ({KIND_LABEL[e.kind]})
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </Card>
      <Card>
        <CardTitle title="Löschliste" sub="Was wann gelöscht oder gesperrt wurde, und ob es auch an den anderen Orten erledigt ist." />
        <div className="mt-3 empty:hidden">
          <ErrorBox message={error?.message ?? places.error?.message} />
        </div>
        {data?.length === 0 && <p className="mt-3 mb-0 text-muted">Noch nichts gelöscht.</p>}
        <ul className="m-0 mt-2 list-none p-0">
          {data?.map((e) => (
            <li key={e.id} className="flex flex-col gap-1.5 border-b border-line-soft py-3 last:border-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">Kunde {e.party_number}</span>
                <Badge tone={e.kind === "locked" ? "info" : "neutral"}>{KIND_LABEL[e.kind]}</Badge>
                <span className="text-[12.5px] text-muted">{new Date(e.created_at).toLocaleDateString("de-DE")}</span>
              </div>
              {Object.keys(e.places).length > 0 && (
                <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-[12.5px]">
                  {Object.entries(e.places).map(([place, done]) => (
                    <Checkbox
                      key={place}
                      label={place}
                      checked={done}
                      disabled={places.isPending}
                      onChange={(ev) => places.mutate({ id: e.id, places: { [place]: ev.target.checked } })}
                    />
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

// ---------- Angaben ----------

function SettingsTab() {
  const { data, error } = usePrivacySettings();
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="text-muted">Lädt …</p>;
  return <SettingsForm data={data} />;
}

/** Fristen und Ergänzungen haben eigene Formulare und bleiben hier, wie sie sind. */
function rest(data: PrivacySettings): SettingsInput {
  const { saved: _saved, ...values } = data;
  return values;
}

function SettingsForm({ data }: { data: PrivacySettings }) {
  const save = useSaveSettings();
  const [recipients, setRecipients] = useState(data.recipients);
  const [authority, setAuthority] = useState(data.authority);
  const [places, setPlaces] = useState(data.places.join("\n"));
  const fields = save.error instanceof ApiError ? save.error.fields : {};

  return (
    <Card>
      <CardTitle title="Angaben für Auskunft und Löschung" sub={data.saved ? undefined : "Das sind Vorschläge. Prüfe sie und speichere einmal."} />
      <form
        className="mt-3 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({
            ...rest(data),
            recipients: recipients.trim(),
            authority: authority.trim(),
            places: places.split("\n").map((x) => x.trim()).filter(Boolean),
          });
        }}
      >
        <ErrorBox message={save.error?.message} />
        <Field label="Wer bekommt Kundendaten?" hint="Steht so in der Auskunft" error={fields.recipients}>
          {(id) => <Textarea id={id} value={recipients} maxLength={2000} onChange={(e) => setRecipients(e.target.value)} />}
        </Field>
        <Field label="Aufsichtsbehörde für Beschwerden" hint="Name und am besten die Webseite der Behörde deines Bundeslandes" error={fields.authority}>
          {(id) => <Input id={id} value={authority} maxLength={500} onChange={(e) => setAuthority(e.target.value)} />}
        </Field>
        <Field label="Weitere Orte mit Kundendaten" hint="Je Zeile einer. Das ERP erinnert bei jeder Auskunft und Löschung daran.">
          {(id) => <Textarea id={id} rows={5} value={places} onChange={(e) => setPlaces(e.target.value)} />}
        </Field>
        <div className="flex items-center gap-3">
          <Button variant="primary" type="submit" disabled={save.isPending || !recipients.trim() || !authority.trim()}>
            Speichern
          </Button>
          {save.isSuccess && (
            <span role="status" className="text-good-text">
              Gespeichert.
            </span>
          )}
        </div>
      </form>
    </Card>
  );
}
