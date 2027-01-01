import { FileDown, Lock, Send, Trash2, XCircle } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  DetailHeader,
  type DetailTab,
  DetailTabs,
  ErrorBox,
  Field,
  type Figure,
  formatDate,
  formatMoney,
  HistoryCard,
  http,
  Input,
  Link,
  saveBlob,
  Textarea,
  useCan,
  useDetailTab,
  useDialog,
  useMe,
  useNavigate,
  useParams,
  useUnsavedChanges,
} from "@auvo/core";

import { type Dunning, DUNNING_STATUS_LABEL, DUNNING_TONE, invoiceRecipient, useDunning, useParty, useRechnungenMutation } from "./api";
import { MailCard } from "./SendCard";

export function DunningDetail() {
  const { id } = useParams();
  const dunning = useDunning(id);
  if (dunning.isError) return <ErrorBox message={dunning.error.message} />;
  if (!dunning.data) return <p className="text-muted">Lädt …</p>;
  return <DunningView key={dunning.data.updated_at} existing={dunning.data} />;
}

/** Dateiname des PDFs (wie im Backend). */
export function dunningFilename(d: Pick<Dunning, "number">): string {
  return `Mahnung_${d.number ?? "Vorschau"}.pdf`;
}

function DunningView({ existing: d }: { existing: Dunning }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const canDun = useCan("rechnungen.dunning");
  const canHistory = useCan("audit.view");
  const me = useMe().data;
  const party = useParty(d.party_id);
  const draft = d.status === "draft";
  const editable = draft && canDun;
  const base = `/api/rechnungen/dunnings/${d.id}`;
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const action = useRechnungenMutation((fn: () => Promise<unknown>) => fn());
  const busy = action.isPending;

  // Angaben und Texte; die Seite wird nach dem Speichern mit den neuen Daten neu aufgebaut (key)
  const [deadline, setDeadline] = useState(d.deadline);
  const [fee, setFee] = useState(d.fee);
  const [intro, setIntro] = useState(d.intro ?? "");
  const [closing, setClosing] = useState(d.closing ?? "");
  const [notes, setNotes] = useState(d.notes ?? "");
  const notesDirty = notes !== (d.notes ?? "");
  const textsDirty =
    deadline !== d.deadline || fee !== d.fee || intro !== (d.intro ?? "") || closing !== (d.closing ?? "");
  const dirty = canDun && (notesDirty || (editable && textsDirty));
  const { allowNext } = useUnsavedChanges(dirty);
  const save = useRechnungenMutation((body: unknown) => http.patch<Dunning>(base, body));

  async function onSave() {
    setErrors({});
    setMessage(null);
    const body = editable ? { deadline, fee: fee || "0", intro, closing, notes } : { notes };
    try {
      await save.mutateAsync(body);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
      if (Object.keys(err.fields).length) selectTab("texts");
    }
  }

  async function run(fn: () => Promise<unknown>, confirm?: { title: string; message?: string; label: string; danger?: boolean }) {
    if (confirm && !(await dialog.confirm({ title: confirm.title, message: confirm.message, confirmLabel: confirm.label, danger: confirm.danger })))
      return;
    setMessage(null);
    try {
      await action.mutateAsync(fn);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  /** Vor Vorschau, Ausstellen und Versand ungespeicherte Angaben speichern. */
  async function saveFirst(): Promise<boolean> {
    if (!dirty) return true;
    try {
      await save.mutateAsync(editable ? { deadline, fee: fee || "0", intro, closing, notes } : { notes });
      return true;
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
      selectTab("texts");
      return false;
    }
  }

  const numbers = d.items.map((i) => i.invoice_number).join(", ");
  const overdue = d.status === "issued" && d.deadline < new Date().toISOString().slice(0, 10);
  const figures: Figure[] = [
    { label: "Gesamt", value: formatMoney(d.total) },
    { label: "Frist", value: formatDate(d.deadline), tone: overdue ? "warn" : undefined },
    { label: "Rechnungen", value: String(d.items.length) },
  ];

  const actions = (
    <>
      {draft && canDun && (
        <>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() =>
              run(
                async () => {
                  await http.del(base);
                  allowNext();
                  navigate("/rechnungen/mahnungen");
                },
                { title: "Entwurf löschen?", label: "Löschen", danger: true },
              )
            }
          >
            <Trash2 size={15} aria-hidden="true" /> Löschen
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() =>
              run(async () => {
                if (await saveFirst()) saveBlob(await http.blob(`${base}/preview`), dunningFilename({ number: null }));
              })
            }
          >
            <FileDown size={15} aria-hidden="true" /> Vorschau
          </Button>
          <Button
            disabled={busy}
            onClick={() =>
              run(
                async () => {
                  if (await saveFirst()) await http.post(`${base}/issue`, {});
                },
                {
                  title: "Mahnung ausstellen?",
                  message: "Sie bekommt ihre Nummer und ist danach unveränderbar (z. B. zum Drucken).",
                  label: "Ausstellen",
                },
              )
            }
          >
            <Lock size={15} aria-hidden="true" /> Ausstellen
          </Button>
        </>
      )}
      {!draft && (
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => run(async () => saveBlob(await http.blob(`${base}/pdf`), dunningFilename(d)))}
        >
          <FileDown size={15} aria-hidden="true" /> PDF
        </Button>
      )}
      {canDun && d.status !== "cancelled" && (
        <Button
          variant="primary"
          disabled={busy}
          onClick={() =>
            void saveFirst().then((ok) => {
              if (ok) setSending(true);
            })
          }
        >
          <Send size={15} aria-hidden="true" /> Senden …
        </Button>
      )}
      {canDun && d.status === "issued" && (
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() =>
            run(() => http.post(`${base}/cancel`, {}), {
              title: "Mahnung stornieren?",
              message: "Die Rechnungen fallen auf die vorige Mahnstufe zurück.",
              label: "Stornieren",
              danger: true,
            })
          }
        >
          <XCircle size={15} aria-hidden="true" /> Stornieren
        </Button>
      )}
    </>
  );

  const invoices = (
    <Card className="overflow-x-auto p-0">
      <table className="w-full min-w-[720px] border-collapse text-[13px]">
        <thead>
          <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
            <th className="px-4 py-2.5 font-semibold">RECHNUNG</th>
            <th className="px-3 py-2.5 font-semibold">DATUM</th>
            <th className="px-3 py-2.5 font-semibold">FÄLLIG</th>
            <th className="px-3 py-2.5 text-right font-semibold">BETRAG</th>
            <th className="px-3 py-2.5 text-right font-semibold">BEZAHLT</th>
            <th className="px-3 py-2.5 text-right font-semibold">OFFEN</th>
            <th className="px-3 py-2.5 text-right font-semibold">ZINSEN</th>
            <th className="px-4 py-2.5 text-right font-semibold">PAUSCHALE</th>
          </tr>
        </thead>
        <tbody>
          {d.items.map((i) => (
            <tr key={i.invoice_id} className="border-t border-line-soft">
              <td className="px-4 py-2.5">
                <Link to={`/rechnungen/${i.invoice_id}`} className="font-mono text-text no-underline hover:text-accent">
                  {i.invoice_number}
                </Link>
              </td>
              <td className="px-3 py-2.5 text-muted">{formatDate(i.invoice_date)}</td>
              <td className="px-3 py-2.5 text-muted">{formatDate(i.due_date)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums">{formatMoney(i.amount_due)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums text-muted">{formatMoney(i.paid_amount)}</td>
              <td className="px-3 py-2.5 text-right font-semibold tabular-nums">{formatMoney(i.open_amount)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums text-muted">
                {Number(i.interest) ? (
                  <>
                    {formatMoney(i.interest)}
                    <div className="text-[11.5px] text-faint">
                      {i.interest_days} Tage ab {formatDate(i.interest_from)}
                    </div>
                  </>
                ) : (
                  "–"
                )}
              </td>
              <td className="px-4 py-2.5 text-right tabular-nums text-muted">
                {Number(i.flat_fee) ? formatMoney(i.flat_fee) : "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-col items-end gap-1 border-t border-line-soft px-4 py-3 tabular-nums">
        <span className="text-muted">Offene Rechnungen {formatMoney(d.open_total)}</span>
        {Number(d.interest_total) > 0 && <span className="text-muted">Verzugszinsen {formatMoney(d.interest_total)}</span>}
        {Number(d.flat_fee_total) > 0 && <span className="text-muted">Pauschale § 288 Abs. 5 BGB {formatMoney(d.flat_fee_total)}</span>}
        {Number(d.fee) > 0 && <span className="text-muted">Mahngebühr {formatMoney(d.fee)}</span>}
        <span className="text-base font-semibold">Gesamt {formatMoney(d.total)}</span>
        {draft && <span className="text-[12px] text-faint">Beträge und Zinsen werden beim Ausstellen neu berechnet.</span>}
      </div>
    </Card>
  );

  const texts = (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Angaben und Texte" sub={editable ? "Vorgaben aus der Mahnstufe; für diese Mahnung änderbar." : undefined} />
      <fieldset disabled={!editable} className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
        <div className="grid items-start gap-3 md:grid-cols-[200px_200px]">
          <Field label="Zahlungsfrist" error={errors.deadline}>
            {(id) => <Input id={id} type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} />}
          </Field>
          <Field label="Mahngebühr (€)" error={errors.fee} hint="nur tatsächliche Kosten">
            {(id) => <Input id={id} inputMode="decimal" value={fee} onChange={(e) => setFee(e.target.value.replace(",", "."))} />}
          </Field>
        </div>
        <Field label="Einleitung" error={errors.intro}>
          {(id) => <Textarea id={id} rows={3} value={intro} onChange={(e) => setIntro(e.target.value)} />}
        </Field>
        <Field label="Schlusstext" error={errors.closing}>
          {(id) => <Textarea id={id} rows={3} value={closing} onChange={(e) => setClosing(e.target.value)} />}
        </Field>
      </fieldset>
      <Field label="Notizen (intern)" error={errors.notes} hint={editable ? undefined : "bleiben änderbar; Speichern im Kopf"}>
        {(id) => <Textarea id={id} rows={2} value={notes} disabled={!canDun} onChange={(e) => setNotes(e.target.value)} />}
      </Field>
    </Card>
  );

  const tabs: DetailTab[] = [
    { key: "invoices", label: "Rechnungen", count: d.items.length, render: () => invoices },
    { key: "texts", label: "Angaben und Texte", render: () => texts },
    {
      key: "history",
      label: "Verlauf",
      hidden: !canHistory,
      render: () => <HistoryCard entityType="rechnungen.dunning" entityId={d.id} />,
    },
  ];
  const [, selectTab] = useDetailTab(tabs);

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/rechnungen/mahnungen", label: "Mahnungen" }}
        number={d.number}
        title={`${d.level_name} an ${d.party_name}`}
        badges={
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
            <Badge tone={DUNNING_TONE[d.status]}>{DUNNING_STATUS_LABEL[d.status]}</Badge>
            {d.consumer && <Badge>Privatkunde</Badge>}
            <span>Mahndatum {formatDate(d.dunning_date)}</span>
            <Link to={`/kunden/${d.party_id}`} className="text-muted hover:text-accent">
              Kundenakte
            </Link>
          </div>
        }
        figures={figures}
        actions={actions}
        dirty={dirty}
        saving={save.isPending}
        onSave={canDun ? () => void onSave() : undefined}
      />

      {!draft && (
        <p className="m-0 border border-line bg-head px-3.5 py-2.5 text-muted">
          Ausgestellt am {formatDate(d.issued_at)} und unveränderbar; Notizen bleiben änderbar.
          {d.sent_at && ` Versendet am ${formatDate(d.sent_at)}.`}
          {d.cancelled_at && ` Storniert am ${formatDate(d.cancelled_at)}.`}
          {d.pdf_sha256 && <span className="block font-mono text-[11.5px] text-faint">SHA-256 des PDFs: {d.pdf_sha256}</span>}
        </p>
      )}

      {sending && (
        <MailCard
          title={`${d.level_name} senden`}
          hint={
            draft
              ? "Die Mahnung wird dabei ausgestellt (Nummer, PDF). Angehängt werden die Mahnung und die PDFs der Rechnungen."
              : "Angehängt werden die Mahnung und die PDFs der Rechnungen."
          }
          url={`${base}/send`}
          to={invoiceRecipient(party.data, d.contact_id)}
          subject={`${d.level_name}${d.number ? ` ${d.number}` : ""} zu ${d.items.length === 1 ? "Rechnung" : "Rechnungen"} ${numbers}`}
          body={`Guten Tag,\n\nanbei erhalten Sie unsere ${d.level_name} als PDF mit den betroffenen Rechnungen.\n\nMit freundlichen Grüßen\n${me?.user.display_name ?? ""}`}
          confirm={draft ? "Mahnung ausstellen und senden? Sie ist danach unveränderbar." : undefined}
          submitLabel={draft ? "Ausstellen und senden" : "Senden"}
          onClose={() => setSending(false)}
        />
      )}

      <ErrorBox message={message} />
      <DetailTabs label="Bereiche der Mahnung" tabs={tabs} />
    </div>
  );
}
