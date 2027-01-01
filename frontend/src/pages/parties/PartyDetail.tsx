import { can, useCan, useMe } from "../../api/auth";
import { installedPartyActions } from "../../modules";
import { HistoryCard } from "../audit/HistoryCard";
import { Archive, ArchiveRestore, FileText, Mail, Pencil, Plus, ShieldCheck, Star, Trash2, UserRound } from "lucide-react";
import { Suspense, type FormEvent, type ReactNode, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";

import { type CustomValues, type FieldDefinition, useFieldDefinitions } from "../../api/fields";
import { ApiError } from "../../api/http";
import {
  type Contact,
  INVOICE_FORMAT_LABEL,
  KIND_LABEL,
  type Party,
  partyList,
  roles,
  useContactMutations,
  useParty,
  useUpdateParty,
} from "../../api/parties";
import { Button, ErrorBox, Field, Input, orNull } from "../../components/form";
import {
  type CustomEdits,
  CustomFieldGrid,
  customPayload,
  formatCustomValue,
  groupDefinitions,
} from "../../components/CustomFields";
import { ModulePartyCards, useVisiblePartyCards } from "../../components/ModulePartyCards";
import { PartyStatsCard } from "../../components/PartyStats";
import { DetailHeader } from "../../components/DetailPage";
import { Badge } from "../../components/feedback";
import { Card, CardTitle, IconButton, TAB_BAR, tabStyle } from "../../components/ui";
import { AddressesCard } from "./AddressesCard";
import { BankAccountsCard } from "./BankAccountsCard";
import { CorrespondenceCard } from "./CorrespondenceCard";
import { RolePill } from "./PartyList";
import { VatCheckRow } from "./VatCheckRow";

export function PartyDetail() {
  const { id = "" } = useParams();
  const { data: p, isLoading, isError, error } = useParty(id);
  // Gesperrt (Datenschutz): nur noch ansehen
  const locked = !!p?.locked_at;
  const canWrite = useCan("parties.write") && !locked;
  const canArchive = useCan("parties.archive") && !locked;
  const canMail = useCan("parties.mail") && !locked;
  const canLetter = useCan("parties.letter") && !locked;
  const canPrivacy = useCan("privacy.manage");
  const me = useMe().data;
  const state = useLocation().state as { mailSent?: boolean; letterCreated?: boolean } | null;
  const mailSent = state?.mailSent;
  const letterCreated = state?.letterCreated;
  const update = useUpdateParty(id);
  const navigate = useNavigate();
  const fields = useFieldDefinitions("party");

  const canHistory = useCan("audit.view");
  const moduleCards = useVisiblePartyCards();
  const [params] = useSearchParams();
  const tabs = PARTY_TABS.filter(
    (t) => (t.key !== "documents" || moduleCards.length > 0) && (t.key !== "history" || canHistory),
  );
  const tab = tabs.find((t) => t.key === params.get("tab"))?.key ?? "overview";

  if (isLoading) return <p className="text-muted">Lädt …</p>;
  if (isError || !p) return <ErrorBox message={error?.message ?? "Nicht gefunden"} />;


  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={partyList(p)}
        number={p.number}
        title={p.display_name}
        badges={
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
            <span>{KIND_LABEL[p.kind]}</span>
            {roles(p).map((r) => (
              <RolePill key={r} role={r} />
            ))}
            {p.no_marketing && <Badge tone="warn">Werbesperre</Badge>}
              {locked ? <Badge tone="warn">Gesperrt</Badge> : p.archived_at && <Badge>Archiviert</Badge>}
            {p.tags.map((t) => (
              <span key={t} className="border border-line px-2 py-0.5 text-[11px]">
                {t}
              </span>
            ))}
            <span title={`Geändert ${new Date(p.updated_at).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}`}>
              angelegt {new Date(p.created_at).toLocaleDateString("de-DE")}
            </span>
          </div>
        }
        actions={
          <>
            {canArchive && (
              <Button variant="ghost" disabled={update.isPending} onClick={() => update.mutate({ archived: !p.archived_at })}>
                {p.archived_at ? <ArchiveRestore size={15} aria-hidden="true" /> : <Archive size={15} aria-hidden="true" />}
                {p.archived_at ? "Wiederherstellen" : "Archivieren"}
              </Button>
            )}
            {canPrivacy && (
              <Button variant="ghost" onClick={() => navigate(`/kunden/${p.id}/datenschutz`)}>
                <ShieldCheck size={15} aria-hidden="true" /> Datenschutz
              </Button>
            )}
            {canLetter && !p.archived_at && (
              <Button variant="secondary" onClick={() => navigate(`/kunden/${p.id}/brief`)}>
                <FileText size={15} aria-hidden="true" /> Brief schreiben
              </Button>
            )}
            {canMail && !p.archived_at && (
              <Button variant="secondary" onClick={() => navigate(`/kunden/${p.id}/mail`)}>
                <Mail size={15} aria-hidden="true" /> E-Mail schreiben
              </Button>
            )}
            {!p.archived_at &&
              installedPartyActions()
                .filter((a) => me?.modules.includes(a.module) && (!a.permission || can(me, a.permission)))
                .map((a) => (
                  <Suspense key={a.key} fallback={null}>
                    <a.Component partyId={p.id} />
                  </Suspense>
                ))}
            {canWrite && (
              <Button variant="primary" onClick={() => navigate(`/kunden/${p.id}/bearbeiten`)}>
                <Pencil size={15} aria-hidden="true" /> Bearbeiten
              </Button>
            )}
          </>
        }
      />
      <ErrorBox message={update.error?.message} />
      {locked && (
        <p role="status" className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          Gesperrt nach Datenschutzrecht: Die Daten sind nur noch gespeichert, weil Belege aufbewahrt werden müssen
          {p.locked_until && ` (bis ${new Date(`${p.locked_until}T00:00:00`).toLocaleDateString("de-DE")})`}. Ändern und
          neue Vorgänge sind nicht möglich.
        </p>
      )}
      {mailSent && (
        <p role="status" className="m-0 text-good-text">
          Die Mail liegt im Postausgang und wird in wenigen Sekunden gesendet.
        </p>
      )}
      {letterCreated && (
        <p role="status" className="m-0 text-good-text">
          Der Brief ist erstellt und unter „Briefe“ abgelegt.
        </p>
      )}

      <PartyTabs tabs={tabs} current={tab} />

      {tab === "overview" && <PartyStatsCard partyId={p.id} />}
      {tab === "overview" && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.1fr)]">
          <div className="flex flex-col gap-4">
            <Card>
              <CardTitle title="Stammdaten" />
              <Dl
                rows={[
                  ["Firmenname", p.company_name],
                  ["Rechtsform", p.legal_form],
                  [p.kind === "sole_trader" ? "Inhaber/in" : "Name", [p.salutation, p.first_name, p.last_name].filter(Boolean).join(" ") || null],
                  ["E-Mail", p.email && <a href={`mailto:${p.email}`} className="text-blue">{p.email}</a>],
                  ["Telefon", p.phone && <a href={`tel:${p.phone}`} className="text-blue">{p.phone}</a>],
                  ["Website", p.website && (/^https?:\/\//i.test(p.website) ? <a href={p.website} target="_blank" rel="noreferrer" className="text-blue">{p.website}</a> : p.website)],
                ]}
              />
            </Card>
            {p.notes && (
              <Card>
                <CardTitle title="Notizen" />
                <p className="mb-0 whitespace-pre-line text-soft">{p.notes}</p>
              </Card>
            )}
          </div>

          <div className="flex flex-col gap-4">
          <Card>
            <CardTitle title="Steuer und Rechnung" />
            <Dl
              rows={[
                ["USt-IdNr.", p.vat_id && <span className="font-mono">{p.vat_id}</span>],
                ["Steuernummer", p.tax_number],
                ["Umsatzsteuer", p.reverse_charge && "Kunde schuldet sie selbst (§ 13b UStG)"],
                ["Rechnungen an", p.invoice_email && <a href={`mailto:${p.invoice_email}`} className="text-blue">{p.invoice_email}</a>],
                ["Leitweg-ID", p.leitweg_id],
                ["Rechnungsformat", INVOICE_FORMAT_LABEL[p.invoice_format]],
                ["Zahlungsziel", `${p.payment_terms_days} Tage`],
                [
                  "Skonto",
                  p.skonto_percent && p.skonto_days != null
                    ? `${Number(p.skonto_percent).toLocaleString("de-DE")} % bei Zahlung in ${p.skonto_days} Tagen`
                    : "Standard der Rechnungen",
                ],
              ]}
            />
            <VatCheckRow party={p} canWrite={canWrite} />
          </Card>
          {fields.isError && <ErrorBox message={`Eigene Felder nicht geladen: ${fields.error.message}`} />}
          {groupDefinitions(fields.data ?? []).map(([group, defs]) => (
            <Card key={group}>
              <CardTitle title={group} />
              <Dl rows={defs.map((d) => [d.label, formatCustomValue(d, p.custom[d.key]) ?? "–"])} />
            </Card>
          ))}
          </div>

          <div className="flex flex-col gap-4">
            {locked ? (
              <Card>
                <CardTitle title="Adressen" />
                <ul className="m-0 mt-2 list-none p-0">
                  {p.addresses.map((a) => (
                    <li key={a.id}>{[a.street, a.street2, `${a.postal_code} ${a.city}`].filter(Boolean).join(", ")}</li>
                  ))}
                </ul>
              </Card>
            ) : (
              <>
                {p.kind !== "person" && <Contacts party={p} />}
                <AddressesCard party={p} />
                <BankAccountsCard party={p} />
              </>
            )}
          </div>
        </div>
      )}
      {tab === "documents" && (
        <div className="flex flex-col gap-4">
          <ModulePartyCards partyId={p.id} />
        </div>
      )}
      {tab === "correspondence" && (
        <CorrespondenceCard partyId={p.id} />
      )}
      {tab === "history" && <HistoryCard entityType="party" entityId={p.id} />}
    </div>
  );
}

function Dl({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, v]) => v !== null && v !== undefined && v !== "");
  return (
    <dl className="mt-3 mb-0 grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-2.5">
      {shown.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="m-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function Contacts({ party }: { party: Party }) {
  const canWrite = useCan("parties.write");
  const m = useContactMutations(party.id);
  const fields = useFieldDefinitions("contact");
  // null = Formular zu, "new" = neuer Ansprechpartner, sonst der bearbeitete
  const [editing, setEditing] = useState<Contact | "new" | null>(null);

  return (
    <Card>
      <div className="flex items-center justify-between">
        <CardTitle title="Ansprechpartner" />
        {canWrite && (
          <Button variant="ghost" onClick={() => setEditing(editing === "new" ? null : "new")} aria-expanded={editing === "new"}>
            <Plus size={15} aria-hidden="true" /> Hinzufügen
          </Button>
        )}
      </div>
      {party.contacts.length === 0 && !editing && <p className="mb-0 text-muted">Noch keine Ansprechpartner.</p>}
      <ul className="m-0 mt-2 list-none p-0">
        {party.contacts.map((k) => (
          <li key={k.id} className="flex items-start gap-3 border-b border-line-soft py-3 last:border-0">
            <UserRound size={18} className="mt-0.5 text-faint" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <div className="font-semibold">
                {[k.salutation, k.first_name, k.last_name].filter(Boolean).join(" ")}
                {k.is_primary && <span className="ml-2 text-[11px] font-semibold text-accent">Haupt</span>}
              </div>
              <div className="text-[12.5px] text-muted">{[k.position, k.department].filter(Boolean).join(" · ")}</div>
              <div className="text-[12.5px] text-soft">{[k.email, k.phone, k.mobile].filter(Boolean).join(" · ")}</div>
              <ContactCustomValues definitions={fields.data ?? []} values={k.custom} />
              {editing !== "new" && editing?.id === k.id && (
                <ContactForm party={party} contact={k} definitions={fields.data ?? []} onClose={() => setEditing(null)} />
              )}
            </div>
            {canWrite && (
            <>
            <IconButton label="Ansprechpartner bearbeiten" onClick={() => setEditing(k)}>
              <Pencil size={15} />
            </IconButton>
            {!k.is_primary && (
              <IconButton label="Zum Hauptansprechpartner machen" onClick={() => m.update.mutate({ id: k.id, is_primary: true })}>
                <Star size={15} />
              </IconButton>
            )}
            <IconButton
              label="Ansprechpartner löschen"
              onClick={() => {
                if (confirm(`${k.last_name} wirklich löschen? Das lässt sich nicht rückgängig machen.`)) m.remove.mutate(k.id);
              }}
            >
              <Trash2 size={15} />
            </IconButton>
            </>
            )}
          </li>
        ))}
      </ul>
      {editing === "new" && (
        <ContactForm party={party} contact={null} definitions={fields.data ?? []} onClose={() => setEditing(null)} />
      )}
    </Card>
  );
}

function ContactCustomValues({ definitions, values }: { definitions: FieldDefinition[]; values: CustomValues }) {
  const shown = definitions
    .map((d) => [d, formatCustomValue(d, values[d.key])] as const)
    .filter(([, v]) => v !== null);
  if (!shown.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-x-3 text-[12.5px] text-soft">
      {shown.map(([d, v]) => (
        <span key={d.key}>
          <span className="text-muted">{d.label}:</span> {v}
        </span>
      ))}
    </div>
  );
}

function ContactForm({
  party,
  contact,
  definitions,
  onClose,
}: {
  party: Party;
  contact: Contact | null;
  definitions: FieldDefinition[];
  onClose: () => void;
}) {
  const m = useContactMutations(party.id);
  const mutation = contact ? m.update : m.add;
  const [c, setC] = useState({
    first_name: contact?.first_name ?? "",
    last_name: contact?.last_name ?? "",
    position: contact?.position ?? "",
    email: contact?.email ?? "",
    phone: contact?.phone ?? "",
  });
  const [edits, setEdits] = useState<CustomEdits>({});
  const err = mutation.error instanceof ApiError ? mutation.error : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body = {
      first_name: orNull(c.first_name),
      last_name: c.last_name.trim(),
      position: orNull(c.position),
      email: orNull(c.email),
      phone: orNull(c.phone),
      custom: customPayload(definitions, edits, contact?.custom, !contact),
    };
    try {
      if (contact) await m.update.mutateAsync({ id: contact.id, ...body });
      else await m.add.mutateAsync(body);
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <form onSubmit={submit} className="mt-3 flex flex-col gap-3 border-t border-line-soft pt-3" noValidate>
      <ErrorBox message={err?.message} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Vorname">{(id) => <Input id={id} value={c.first_name} onChange={(e) => setC({ ...c, first_name: e.target.value })} />}</Field>
        <Field label="Nachname *" error={err?.fields.last_name}>
          {(id) => <Input id={id} value={c.last_name} onChange={(e) => setC({ ...c, last_name: e.target.value })} />}
        </Field>
        <Field label="Funktion">{(id) => <Input id={id} value={c.position} onChange={(e) => setC({ ...c, position: e.target.value })} />}</Field>
        <Field label="Telefon">{(id) => <Input id={id} type="tel" value={c.phone} onChange={(e) => setC({ ...c, phone: e.target.value })} />}</Field>
        <Field label="E-Mail" error={err?.fields.email} className="sm:col-span-2">
          {(id) => <Input id={id} type="email" value={c.email} onChange={(e) => setC({ ...c, email: e.target.value })} />}
        </Field>
      </div>
      {definitions.length > 0 && (
        <CustomFieldGrid
          definitions={definitions}
          edits={edits}
          base={contact?.custom}
          creating={!contact}
          onEdit={(key, v) => setEdits((s) => ({ ...s, [key]: v }))}
          errors={err?.fields}
        />
      )}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="primary" type="submit" disabled={mutation.isPending}>
          Speichern
        </Button>
      </div>
    </form>
  );
}

type PartyTab = "overview" | "documents" | "correspondence" | "history";

/** Tabs der Kundenakte; der Tab steht in der Adresse (?tab=…), damit Links ihn öffnen. */
const PARTY_TABS: { key: PartyTab; label: string }[] = [
  { key: "overview", label: "Übersicht" },
  { key: "documents", label: "Belege" },
  { key: "correspondence", label: "Schriftverkehr" },
  { key: "history", label: "Verlauf" },
];

function PartyTabs({ tabs, current }: { tabs: { key: PartyTab; label: string }[]; current: PartyTab }) {
  return (
    <nav aria-label="Bereiche der Kundenakte" className={TAB_BAR}>
      {tabs.map((t) => (
        <Link
          key={t.key}
          to={t.key === "overview" ? "?" : `?tab=${t.key}`}
          replace
          aria-current={t.key === current ? "page" : undefined}
          className={tabStyle(t.key === current)}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
