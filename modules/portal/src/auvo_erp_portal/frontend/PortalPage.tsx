import { FileUp } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  http,
  Link,
  saveBlob,
  Textarea,
  useCan,
  useMutation,
  useQuery,
  useQueryClient,
} from "@auvo/core";

import type { Access } from "./AccessCard";

type Kind = "terms" | "withdrawal" | "warranty";
type Stored = { id: string; kind: Kind; filename: string; size: number; created_at: string };
export type PortalState = { url: string | null; documents: Stored[]; consumer_gaps: string[] };
export type Withdrawal = {
  id: string;
  name: string;
  contract: string;
  scope: string | null;
  email: string;
  received_at: string;
  path: string | null;
  party_id: string | null;
  handled_at: string | null;
  handled_by: string | null;
  note: string | null;
};

const DOCUMENTS: [Kind, string, string][] = [
  ["terms", "AGB", "PDF. Firmenkunden bestätigen sie bei der Annahme ebenfalls."],
  ["withdrawal", "Widerrufsbelehrung", "PDF mit Muster-Widerrufsformular."],
  ["warranty", "Mitteilung zur Gewährleistung", "EU-einheitliche Mitteilung, als PNG oder JPEG wird sie direkt angezeigt, sonst PDF."],
];
const KEY = ["portal"];
const at = (iso: string) => `${new Date(iso).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "medium" })} Uhr`;

/** Seite „Kundenportal“: Widerrufe bearbeiten, Rechtstexte hinterlegen. */
export function PortalPage() {
  const canWrite = useCan("portal.write");
  const state = useQuery({ queryKey: [...KEY, "state"], queryFn: () => http.get<PortalState>("/api/portal/state") });
  const list = useQuery({ queryKey: [...KEY, "withdrawals"], queryFn: () => http.get<Withdrawal[]>("/api/portal/withdrawals") });
  const access = useQuery({ queryKey: [...KEY, "access"], queryFn: () => http.get<Access[]>("/api/portal/access") });
  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold">Kundenportal</h1>
      <ErrorBox message={state.error?.message ?? list.error?.message} />
      <Card className="flex flex-col gap-3">
        <CardTitle title="Widerrufe" sub="Der Kunde hat schon eine Eingangsbestätigung. Bitte prüfen, ob ein Widerrufsrecht besteht, und antworten." />
        {list.data?.length === 0 && <p className="m-0 text-muted">Keine Widerrufe.</p>}
        {!!list.data?.length && (
          <ul className="m-0 flex list-none flex-col p-0">
            {list.data.map((w) => (
              <WithdrawalRow key={w.id} item={w} canWrite={canWrite} />
            ))}
          </ul>
        )}
      </Card>
      {!!access.data?.length && (
        <Card className="flex flex-col gap-3">
          <CardTitle title="Zugänge" sub="Freigeschaltet wird in der Kundenakte, Tab „Belege“." />
          <ul className="m-0 flex list-none flex-col p-0">
            {access.data.map((a) => (
              <li key={`${a.party_id}/${a.contact_id}`} className="flex flex-wrap gap-x-3 border-t border-line-soft py-2 first:border-t-0">
                <Link to={`/kunden/${a.party_id}`}>{a.name}</Link>
                <span className="break-words text-muted">
                  {a.email ?? "keine E-Mail-Adresse"} · {a.last_login_at ? `zuletzt angemeldet am ${formatDate(a.last_login_at)}` : "noch nie angemeldet"}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {state.data && <Documents state={state.data} canWrite={canWrite} />}
    </div>
  );
}

function WithdrawalRow({ item: w, canWrite }: { item: Withdrawal; canWrite: boolean }) {
  const client = useQueryClient();
  const [note, setNote] = useState(w.note ?? "");
  const save = useMutation({
    mutationFn: (done: boolean) => http.post<Withdrawal>(`/api/portal/withdrawals/${w.id}/handle`, { done, note: note.trim() || null }),
    onSuccess: () => client.invalidateQueries(),
  });
  const open = w.handled_at === null;
  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Badge tone={open ? "warn" : "good"}>{open ? "Offen" : "Bearbeitet"}</Badge>
        <span className="font-semibold break-words">{w.contract}</span>
        <span className="text-muted">eingegangen {at(w.received_at)}</span>
      </div>
      <span className="break-words">
        {w.name}, <a href={`mailto:${w.email}`}>{w.email}</a>
        {w.path && (
          <>
            {" · "}
            <Link to={w.path}>Vertrag öffnen</Link>
          </>
        )}
        {w.party_id && (
          <>
            {" · "}
            <Link to={`/kunden/${w.party_id}`}>Kunde öffnen</Link>
          </>
        )}
      </span>
      <span className="break-words whitespace-pre-line">Umfang: {w.scope ?? "gesamter Vertrag"}</span>
      {!w.path && open && <span className="text-[12.5px] text-muted">Kein online geschlossener Vertrag erkannt, bitte selbst zuordnen.</span>}
      {canWrite && open && (
        <>
          <Field label="Notiz">{(id) => <Textarea id={id} rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <div>
            <Button disabled={save.isPending} onClick={() => save.mutate(true)}>
              Als bearbeitet ablegen
            </Button>
          </div>
        </>
      )}
      {!open && (
        <span className="text-[12.5px] text-muted">
          am {formatDate(w.handled_at)} von {w.handled_by}
          {w.note && `: ${w.note}`}
        </span>
      )}
      {canWrite && !open && (
        <div>
          <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate(false)}>
            Wieder öffnen
          </Button>
        </div>
      )}
      <ErrorBox message={save.error?.message} />
    </li>
  );
}

function Documents({ state, canWrite }: { state: PortalState; canWrite: boolean }) {
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const upload = useMutation({
    mutationFn: ({ kind, file }: { kind: Kind; file: File }) => {
      const form = new FormData();
      form.append("kind", kind);
      form.append("file", file);
      return http.upload<PortalState>("/api/portal/documents", form);
    },
    onMutate: () => setError(null),
    onError: (err) => setError(err instanceof ApiError ? (err.fields.file ?? err.message) : "Hochladen fehlgeschlagen"),
    onSuccess: () => client.invalidateQueries(),
  });
  const gaps = state.consumer_gaps;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Rechtstexte" sub="Eine neue Datei ersetzt die alte. Bitte vorher prüfen lassen, z. B. von IHK oder Anwalt." />
      {!state.url && <p className="m-0 text-muted">Das Portal hat noch keine Adresse, siehe Anleitung zum Betrieb.</p>}
      <p className={`m-0 border px-3.5 py-2.5 ${gaps.length ? "border-warn bg-warn-bg text-warn-text" : "border-good bg-good-bg text-good-text"}`}>
        {gaps.length ? `Privatkunden können noch nicht online bestellen. Es fehlt: ${gaps.join(", ")}.` : "Privatkunden können online bestellen."}
      </p>
      <ul className="m-0 flex list-none flex-col p-0">
        {DOCUMENTS.map(([kind, label, hint]) => {
          const doc = state.documents.find((d) => d.kind === kind);
          return (
            <li key={kind} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-3 first:border-t-0">
              <div className="min-w-0 flex-[1_1_240px]">
                <span className="font-semibold">{label}</span>
                <span className="block text-[12.5px] break-words text-muted">
                  {doc ? `${doc.filename}, hinterlegt am ${formatDate(doc.created_at)}` : hint}
                </span>
              </div>
              {doc && (
                <Button variant="ghost" onClick={async () => saveBlob(await http.blob(`/api/portal/documents/${doc.id}/content`), doc.filename)}>
                  Herunterladen
                </Button>
              )}
              {canWrite && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 border border-info-line bg-info-bg px-3.5 py-2 text-[13px] font-semibold text-blue hover:bg-info-hover has-disabled:opacity-50 has-focus-visible:outline-2 has-focus-visible:outline-accent">
                  <FileUp size={15} aria-hidden="true" /> {doc ? "Ersetzen" : "Hochladen"}
                  <input
                    type="file"
                    className="sr-only"
                    aria-label={`${label} ${doc ? "ersetzen" : "hochladen"}`}
                    accept={kind === "warranty" ? "application/pdf,image/png,image/jpeg" : "application/pdf"}
                    disabled={upload.isPending}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      e.target.value = "";
                      if (file) upload.mutate({ kind, file });
                    }}
                  />
                </label>
              )}
            </li>
          );
        })}
      </ul>
      <ErrorBox message={error} />
      <p className="m-0 text-[12.5px] text-muted">
        Zahlungsarten, Liefergebiet und die Freischaltung stehen unter Einstellungen → Module → Kundenportal.
      </p>
    </Card>
  );
}
