import { useQueryClient } from "@tanstack/react-query";
import { Download, FileText, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useCan } from "../../api/auth";
import { saveBlob } from "../../api/http";
import { type Party, useParty } from "../../api/parties";
import {
  type Access,
  accessFile,
  contactPreview,
  type ErasurePreview,
  useAccess,
  useErase,
  useEraseContact,
  useErasurePreview,
} from "../../api/privacy";
import { DetailHeader } from "../../components/DetailPage";
import { useDialog } from "../../components/dialog";
import { Badge } from "../../components/feedback";
import { Button, Checkbox, ErrorBox, Field, Input } from "../../components/form";
import { Card, CardTitle, TAB_BAR, tabStyle } from "../../components/ui";
import { formatDate } from "../../lines/calc";

const TABS = [
  { key: "auskunft", label: "Auskunft" },
  { key: "loeschen", label: "Löschen" },
  { key: "ansprechpartner", label: "Ansprechpartner" },
] as const;

/** Auskunft und Löschung zu einem Kunden, erreichbar aus der Kundenakte und dem Datenschutz-Center. */
export function PartyPrivacy() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const allowed = useCan("privacy.manage");
  const { data: p, error } = useParty(id);
  const tabs = TABS.filter((t) => t.key !== "ansprechpartner" || (p?.contacts.length ?? 0) > 0);
  const tab = tabs.find((t) => t.key === params.get("tab"))?.key ?? "auskunft";

  if (!allowed) return <ErrorBox message="Für diese Seite fehlt dir das Recht „Auskunft geben, Kunden löschen und sperren“." />;
  if (error) return <ErrorBox message={error.message} />;
  if (!p) return <p className="text-muted">Lädt …</p>;
  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: `/kunden/${p.id}`, label: "Kundenakte" }}
        number={p.number}
        title={`Datenschutz: ${p.display_name}`}
        badges={p.locked_at && <Badge tone="warn">Gesperrt</Badge>}
      />
      <nav aria-label="Datenschutz zum Kunden" className={TAB_BAR}>
        {tabs.map((t) => (
          <Link key={t.key} to={`?tab=${t.key}`} replace aria-current={t.key === tab ? "page" : undefined} className={tabStyle(t.key === tab)}>
            {t.label}
          </Link>
        ))}
      </nav>
      {tab === "auskunft" && <AccessTab partyId={p.id} />}
      {tab === "loeschen" && <ErasureTab partyId={p.id} />}
      {tab === "ansprechpartner" && <ContactsTab party={p} />}
    </div>
  );
}

function Places({ places, text }: { places: string[]; text: string }) {
  if (places.length === 0) return null;
  return (
    <Card>
      <CardTitle title="Das kennt das ERP nicht" sub={text} />
      <ul className="mt-2 mb-0 list-disc pl-5">
        {places.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
      <p className="mt-2 mb-0 text-[12.5px] text-muted">
        Die Liste änderst du unter <Link to="/system/datenschutz?tab=angaben" className="text-accent underline">Datenschutz → Angaben</Link>.
      </p>
    </Card>
  );
}

// ---------- Auskunft ----------

function AccessTab({ partyId }: { partyId: string }) {
  const { data, error } = useAccess(partyId);
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="text-muted">Daten werden zusammengestellt …</p>;
  return <AccessView data={data} />;
}

function AccessView({ data }: { data: Access }) {
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<"pdf" | "zip" | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const total = data.sections.reduce((n, s) => n + s.items.length, 0);

  const toggle = (keys: string[], on: boolean) =>
    setExcluded((old) => {
      const next = new Set(old);
      for (const k of keys) {
        if (on) next.delete(k);
        else next.add(k);
      }
      return next;
    });

  async function download(format: "pdf" | "zip") {
    setBusy(format);
    setFailed(null);
    try {
      saveBlob(await accessFile(data.party_id, format, [...excluded]), `Auskunft ${data.number}.${format}`);
    } catch (e) {
      setFailed((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <Card>
        <CardTitle
          title="Auskunft erstellen"
          sub={`${total - excluded.size} von ${total} Einträgen ausgewählt. Sieh sie durch, bevor du etwas verschickst: Mails und Notizen können Angaben über andere Personen enthalten. Prüfe auch, ob die Anfrage wirklich von dieser Person kommt.`}
        />
        {!data.settings_saved && (
          <p role="status" className="mt-3 mb-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
            Empfänger und Aufsichtsbehörde stehen noch auf den Vorschlägen. Prüfe sie einmal unter{" "}
            <Link to="/system/datenschutz?tab=angaben" className="text-accent underline">Datenschutz → Angaben</Link>.
          </p>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" disabled={!!busy} onClick={() => download("zip")}>
            <Download size={15} aria-hidden="true" /> {busy === "zip" ? "Wird erstellt …" : "Alles als ZIP"}
          </Button>
          <Button disabled={!!busy} onClick={() => download("pdf")}>
            <FileText size={15} aria-hidden="true" /> {busy === "pdf" ? "Wird erstellt …" : "Nur das Schreiben (PDF)"}
          </Button>
        </div>
        <p className="mt-2 mb-0 text-[12.5px] text-muted">
          Das ZIP enthält das Schreiben, alle Angaben in einer maschinenlesbaren Datei und die Belege, Briefe und
          Anhänge.
        </p>
        <div className="mt-3 empty:hidden">
          <ErrorBox message={failed} />
        </div>
      </Card>
      <Places places={data.places} text="Schau vor der Antwort auch hier nach:" />
      {data.sections.map((s) => {
        const keys = s.items.map((i) => i.key);
        const chosen = keys.filter((k) => !excluded.has(k)).length;
        return (
          <Card key={s.label}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle title={`${s.label} (${chosen} von ${keys.length})`} />
              <Button variant="ghost" onClick={() => toggle(keys, chosen === 0)}>
                {chosen === 0 ? "Alle auswählen" : "Alle abwählen"}
              </Button>
            </div>
            <ul className="m-0 mt-2 list-none p-0">
              {s.items.map((i) => (
                <li key={i.key} className="border-b border-line-soft py-2.5 last:border-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <Checkbox label={i.title} checked={!excluded.has(i.key)} onChange={(e) => toggle([i.key], e.target.checked)} />
                    {i.day && <span className="text-[12.5px] text-muted">{formatDate(i.day)}</span>}
                  </div>
                  {Object.keys(i.fields).length > 0 && (
                    <div className="mt-1 pl-6 text-[12.5px] break-words whitespace-pre-line text-soft">
                      {Object.entries(i.fields).map(([k, v]) => (
                        <div key={k}>
                          <span className="text-muted">{k}:</span> {v}
                        </div>
                      ))}
                    </div>
                  )}
                  {i.content && (
                    <details className="mt-1 pl-6 text-[12.5px]">
                      <summary className="cursor-pointer text-muted">Text ansehen</summary>
                      <p className="mt-1 mb-0 break-words whitespace-pre-line text-soft">{i.content}</p>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </Card>
        );
      })}
    </>
  );
}

// ---------- Löschen ----------

function ErasureTab({ partyId }: { partyId: string }) {
  const [keepOffers, setKeepOffers] = useState(true);
  const { data, error, isFetching } = useErasurePreview(partyId, keepOffers);
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="text-muted">Vorschau wird erstellt …</p>;
  return <ErasureView partyId={partyId} data={data} loading={isFetching} onKeepOffers={setKeepOffers} />;
}

function ErasureView({
  partyId,
  data,
  loading,
  onKeepOffers,
}: {
  partyId: string;
  data: ErasurePreview;
  loading: boolean;
  onKeepOffers: (v: boolean) => void;
}) {
  const erase = useErase(partyId);
  const dialog = useDialog();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [number, setNumber] = useState("");
  const locking = data.result === "lock";
  const until = data.locked_until && formatDate(data.locked_until);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await dialog.confirm({
      title: locking ? "Daten löschen und Kunden sperren?" : "Kunden endgültig löschen?",
      message: "Das lässt sich nicht rückgängig machen.",
      confirmLabel: locking ? "Löschen und sperren" : "Endgültig löschen",
      danger: true,
    });
    if (!ok) return;
    try {
      await erase.mutateAsync({ keep_offers: data.keep_offers, fingerprint: data.fingerprint, number });
    } catch {
      return; // angezeigt über erase.error
    }
    await navigate("/system/datenschutz?tab=loeschliste", { replace: true });
    // erst nach dem Wechsel: Die Akte gibt es nicht mehr
    qc.removeQueries({ queryKey: ["party", partyId] });
    await qc.invalidateQueries();
  }

  return (
    <>
      <Card>
        <CardTitle
          title={locking ? `Wird gesperrt bis ${until}` : "Wird vollständig gelöscht"}
          sub={
            locking
              ? "Belege mit Aufbewahrungspflicht müssen bleiben. Alles andere wird gelöscht, auch alte Werte im Protokoll. Der Kunde verschwindet aus Listen und Suche; ansehen darf ihn nur, wer das Recht „Gesperrte Kunden ansehen“ hat. In den Belegen selbst steht der Name weiter."
              : "Es gibt keine Belege, die aufbewahrt werden müssen. Der Kunde und alles unten verschwinden, auch die alten Werte im Protokoll."
          }
        />
        {data.has_offers && (
          <div className="mt-3">
            <Checkbox
              label="Angebote ohne Auftrag 6 Jahre behalten"
              checked={data.keep_offers}
              disabled={loading}
              onChange={(e) => onKeepOffers(e.target.checked)}
            />
            <p className="mt-1 mb-0 pl-6 text-[12.5px] text-muted">
              Ob solche Angebote als Geschäftsbriefe zählen, ist nicht eindeutig. Behalten ist die vorsichtige Wahl; im
              Zweifel frag deine Steuerberatung.
            </p>
          </div>
        )}
      </Card>

      {data.blockers.length > 0 && (
        <div role="alert" className="border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          Erst abschließen, dann löschen:
          <ul className="m-0 list-disc pl-5">
            {data.blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        </div>
      )}

      {data.sections.map((s) => (
        <Card key={s.label}>
          <CardTitle title={s.label} />
          <ul className="m-0 mt-2 list-none p-0">
            {s.items.map((i, n) => (
              <li key={n} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line-soft py-2 last:border-0">
                <span className="min-w-0 break-words">
                  {i.title}
                  {i.day && <span className="ml-2 text-[12.5px] text-muted">{formatDate(i.day)}</span>}
                </span>
                <span className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
                  {i.reason}
                  {i.keep ? (
                    <Badge tone="info">{i.until ? `bleibt bis ${formatDate(i.until)}` : "bleibt"}</Badge>
                  ) : (
                    <Badge tone="warn">wird gelöscht</Badge>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      ))}

      <Places places={data.places} text="Lösche dort von Hand. Du kannst es danach in der Löschliste abhaken:" />

      {data.blockers.length === 0 && (
        <Card>
          <CardTitle title={locking ? "Löschen und sperren" : "Endgültig löschen"} sub={`Gib zur Bestätigung die Kundennummer ${data.number} ein.`} />
          <form onSubmit={submit} className="mt-3 flex flex-col gap-3">
            <Field label="Kundennummer" className="max-w-56">
              {(id) => <Input id={id} value={number} autoComplete="off" onChange={(e) => setNumber(e.target.value)} />}
            </Field>
            <ErrorBox message={erase.error?.message} />
            <div>
              <Button variant="danger" type="submit" disabled={number.trim() !== data.number || erase.isPending || loading}>
                <Trash2 size={15} aria-hidden="true" />
                {locking ? "Löschen und sperren" : "Endgültig löschen"}
              </Button>
            </div>
          </form>
        </Card>
      )}
    </>
  );
}

// ---------- Einzelne Ansprechpartner ----------

function ContactsTab({ party }: { party: Party }) {
  const erase = useEraseContact(party.id);
  const dialog = useDialog();
  const [failed, setFailed] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function remove(id: string) {
    setFailed(null);
    try {
      const p = await contactPreview(party.id, id);
      const ok = await dialog.confirm({
        title: `${p.name} löschen?`,
        message: `Die Kontaktdaten und die alten Werte im Protokoll verschwinden endgültig. Belege und Schriftwechsel gehören zu ${p.party_name} und bleiben${p.mails ? `, darunter ${p.mails === 1 ? "eine gesendete Mail" : `${p.mails} gesendete Mails`} an diese Person` : ""}.`,
        confirmLabel: "Endgültig löschen",
        danger: true,
      });
      if (!ok) return;
      await erase.mutateAsync(id);
      setDone(p.places.length ? `Gelöscht. Prüfe auch: ${p.places.join(", ")}.` : "Gelöscht.");
    } catch (e) {
      setFailed((e as Error).message);
    }
  }

  return (
    <Card>
      <CardTitle
        title="Ansprechpartner löschen"
        sub="Wenn eine einzelne Person die Löschung verlangt. Die Firma bleibt. Anders als in der Kundenakte verschwinden auch die alten Werte im Protokoll."
      />
      <div className="mt-3 flex flex-col gap-2 empty:hidden">
        <ErrorBox message={failed} />
        {done && (
          <p role="status" className="m-0 text-good-text">
            {done}
          </p>
        )}
      </div>
      <ul className="m-0 mt-2 list-none p-0">
        {party.contacts.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft py-2.5 last:border-0">
            <span>
              {[c.salutation, c.first_name, c.last_name].filter(Boolean).join(" ")}
              {c.email && <span className="ml-2 text-[12.5px] text-muted">{c.email}</span>}
            </span>
            <Button variant="danger" disabled={erase.isPending} onClick={() => remove(c.id)} aria-label={`${c.last_name} löschen`}>
              <Trash2 size={15} aria-hidden="true" /> Löschen
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
