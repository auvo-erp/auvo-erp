import { FileDown, FilePen, Lock, Send, Trash2, XCircle } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  type CustomEdits,
  CustomFieldCards,
  customPayload,
  DetailHeader,
  type DetailTab,
  DetailTabs,
  FlowBar,
  FlowTab,
  ErrorBox,
  Field,
  type Figure,
  formatDate,
  formatMoney,
  fromInput,
  HistoryCard,
  http,
  Input,
  type LineRow,
  lineRowFromLine,
  LinesEditor,
  linesPayload,
  LineTotals,
  Link,
  orNull,
  PartyPicker,
  previewTotals,
  saveBlob,
  Select,
  type TaxCase,
  TaxCaseCard,
  Textarea,
  toInput,
  untaxedMode,
  useCan,
  useDetailTab,
  useDialog,
  useFieldDefinitions,
  useNavigate,
  useParams,
  useSearchParams,
  useSlotTabs,
  useUnsavedChanges,
} from "@auvo/core";

import {
  addDays,
  CORRECTABLE,
  EINVOICE_LABEL,
  type EInvoiceFormat,
  type Invoice,
  type InvoiceInput,
  ITEM_SEARCH,
  type Kind,
  KIND_LABEL,
  kindLabel,
  openAmount,
  partyFormatLabel,
  pdfFilename,
  today,
  useInvoice,
  useParty,
  useRechnungenMutation,
  useSettings,
  useTexts,
} from "./api";
import { DunningCard } from "./DunningCard";
import { EInvoiceCard } from "./EInvoiceCard";
import { ProofsCard } from "./ProofsCard";
import { useEInvoiceStatus } from "./einvoiceApi";
import { DeductionsCard, FromOrder, OrdersOfParty, TextPicker } from "./InvoiceParts";
import { PaymentsCard } from "./PaymentsCard";
import { SendCard } from "./SendCard";
import { StatusBadge } from "./StatusBadge";

const ENTITY = "rechnungen.invoice";
const NEW_KINDS: Kind[] = ["invoice", "advance", "final", "credit_note"];

type FormState = {
  kind: Kind;
  party_id: string;
  party_name: string;
  contact_id: string;
  invoice_date: string;
  service_date: string;
  service_date_end: string;
  // leer: Zahlungsziel des Kunden
  terms: string;
  due_date: string;
  // Skonto; beim Anlegen leer: vom Kunden bzw. Standard der Einstellungen
  skonto: string;
  skonto_days: string;
  customer_reference: string;
  // E-Rechnung (seit 0.8): leer = wie beim Kunden
  einvoice_format: EInvoiceFormat | "";
  leitweg_id: string;
  subject: string;
  intro: string;
  closing: string;
  discount: string;
  notes: string;
};

/**
 * Skonto für die API: beim Bearbeiten immer beide Werte (leer = kein Skonto), beim Anlegen nur
 * wenn eingetragen (sonst setzt der Server den Skonto des Kunden bzw. den Standard).
 */
export function skontoPayload(
  f: Pick<FormState, "skonto" | "skonto_days">,
  editing: boolean,
): Pick<InvoiceInput, "skonto_percent" | "skonto_days"> {
  if (!editing && f.skonto.trim() === "" && f.skonto_days.trim() === "") return {};
  return {
    skonto_percent: fromInput(f.skonto),
    skonto_days: f.skonto_days.trim() === "" ? null : Number(f.skonto_days),
  };
}

/** Fälligkeit von Hand gesetzt (weicht von Rechnungsdatum + Zahlungsziel ab)? */
export function customDue(inv: Pick<Invoice, "invoice_date" | "payment_terms_days" | "due_date">): boolean {
  return inv.due_date !== addDays(inv.invoice_date, inv.payment_terms_days);
}

export function fromInvoice(inv: Invoice): FormState {
  return {
    kind: inv.kind,
    party_id: inv.party_id,
    party_name: inv.party_name,
    contact_id: inv.contact_id ?? "",
    invoice_date: inv.invoice_date,
    service_date: inv.service_date,
    service_date_end: inv.service_date_end ?? "",
    terms: String(inv.payment_terms_days),
    due_date: inv.due_date,
    skonto: inv.skonto_percent ? toInput(inv.skonto_percent) : "",
    skonto_days: inv.skonto_days == null ? "" : String(inv.skonto_days),
    customer_reference: inv.customer_reference ?? "",
    einvoice_format: inv.einvoice_format ?? "",
    leitweg_id: inv.leitweg_id ?? "",
    subject: inv.subject ?? "",
    intro: inv.intro ?? "",
    closing: inv.closing ?? "",
    discount: Number(inv.discount_percent) ? toInput(inv.discount_percent) : "",
    notes: inv.notes ?? "",
  };
}

/** Fehlerfelder, die im Tab „Positionen“ stehen; alle anderen im Tab „Angaben“. */
export function tabOfField(field: string): "lines" | "details" {
  return field.startsWith("lines") || field === "discount_percent" || field.startsWith("tax_") || field === "advance_ids" ? "lines" : "details";
}

/** Format, das beim Festschreiben gilt: Rechnung, sonst Kunde, sonst Einstellung („standard“). */
export function effectiveFormat(
  own: EInvoiceFormat | "",
  party: EInvoiceFormat | "standard" | undefined,
  standard: EInvoiceFormat | undefined,
): EInvoiceFormat | undefined {
  if (own) return own;
  if (party && party !== "standard") return party;
  return standard;
}

export function InvoiceForm() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const invoice = useInvoice(id);
  const orderId = params.get("auftrag");
  if (!id && orderId) return <FromOrder orderId={orderId} />;
  if (id && invoice.isLoading) return <p className="text-muted">Lädt …</p>;
  if (id && invoice.isError) return <ErrorBox message={invoice.error.message} />;
  // Formular erst mit geladenen Daten; key: andere Rechnung = neues Formular
  return <InvoiceEditor key={id ?? "neu"} existing={id ? invoice.data : undefined} />;
}

/** Verweise auf Auftrag, stornierte bzw. korrigierte Rechnung und Korrekturen. */
function References({ invoice }: { invoice: Invoice }) {
  const parts: ReactNode[] = [];
  const link = (to: string, text: string) => (
    <Link to={to} className="text-muted hover:text-accent">
      {text}
    </Link>
  );
  if (invoice.order_number && invoice.order_id)
    parts.push(<span key="order">aus Auftrag {link(`/auftraege/${invoice.order_id}`, invoice.order_number)}</span>);
  if (invoice.cancels_number && invoice.cancels_id)
    parts.push(
      <span key="cancels">
        {invoice.kind === "credit_note" ? "korrigiert " : "storniert "}
        {link(`/rechnungen/${invoice.cancels_id}`, invoice.cancels_number)}
      </span>,
    );
  if (invoice.cancelled_by_number && invoice.cancelled_by_id)
    parts.push(
      <span key="cancelled">storniert durch {link(`/rechnungen/${invoice.cancelled_by_id}`, invoice.cancelled_by_number)}</span>,
    );
  if (invoice.credit_notes.length > 0)
    parts.push(
      <span key="credit">
        {"korrigiert durch "}
        {invoice.credit_notes.map((c, i) => (
          <span key={c.id}>
            {i > 0 && ", "}
            {link(`/rechnungen/${c.id}`, c.number ?? "Entwurf")}
            {` (${formatMoney(c.total_gross)})`}
          </span>
        ))}
      </span>,
    );
  if (parts.length === 0) return null;
  return <span className="flex flex-wrap gap-x-3 text-[12.5px] text-muted">{parts}</span>;
}

function InvoiceEditor({ existing }: { existing: Invoice | undefined }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const [params] = useSearchParams();
  const canWrite = useCan("rechnungen.write");
  const canCancel = useCan("rechnungen.cancel");
  const canHistory = useCan("audit.view");
  const editing = existing !== undefined;
  const status = existing?.status ?? "draft";
  const draft = status === "draft";
  const readOnly = !canWrite || !draft;
  const fields = useFieldDefinitions(ENTITY);
  const texts = useTexts().data ?? [];
  const settings = useSettings().data;
  const einvoiceStatus = useEInvoiceStatus(useCan("rechnungen.erechnung.read"));

  const [f, setF] = useState<FormState>(() =>
    existing
      ? fromInvoice(existing)
      : {
          kind: "invoice",
          party_id: params.get("kunde") ?? "",
          party_name: "",
          contact_id: "",
          invoice_date: today(),
          service_date: "",
          service_date_end: "",
          terms: "",
          due_date: "",
          skonto: "",
          skonto_days: "",
          customer_reference: "",
          einvoice_format: "",
          leitweg_id: "",
          subject: "",
          intro: "",
          closing: "",
          discount: "",
          notes: "",
        },
  );
  // Fälligkeit folgt Rechnungsdatum und Zahlungsziel, bis sie selbst gesetzt wird
  const [dueTouched, setDueTouched] = useState(() => !!existing && customDue(existing));
  const [rows, setRows] = useState<LineRow[]>(() => existing?.lines.map(lineRowFromLine) ?? []);
  const [advanceIds, setAdvanceIds] = useState<string[]>(() => existing?.deductions.map((d) => d.advance_id) ?? []);
  // Umsatzsteuer (seit 0.96); undefined: Vorgabe des Kunden (§ 13b), auch nach einem Kundenwechsel
  const [tax, setTax] = useState<{ value: TaxCase | null | undefined; reason: string }>(() => ({
    value: existing ? existing.tax_case : undefined,
    reason: existing?.tax_reason ?? "",
  }));
  const [customEdits, setCustomEdits] = useState<CustomEdits>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [sending, setSending] = useState(false);
  const party = useParty(f.party_id || null);

  const touch = () => setTouched(true);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setF((s) => ({ ...s, [key]: value }));
    touch();
  };
  const text = (key: keyof FormState) => ({
    value: f[key],
    onChange: (e: { target: { value: string } }) => set(key, e.target.value),
  });

  // Festgeschrieben: nur die Notizen sind noch änderbar
  const notesDirty = !!existing && f.notes !== (existing.notes ?? "");
  const dirty = canWrite && (draft ? touched : notesDirty);
  const { allowNext } = useUnsavedChanges(dirty);

  const termsDays = f.terms === "" ? (party.data?.payment_terms_days ?? null) : Number(f.terms);
  const dueShown = dueTouched || termsDays === null || !f.invoice_date ? f.due_date : addDays(f.invoice_date, termsDays);

  // Vorschau während der Eingabe, sonst die gespeicherten Werte der API
  const live = (draft && touched) || !existing;
  const smallBusiness = existing && !draft ? existing.small_business : (settings?.small_business ?? false);
  const taxCase = smallBusiness ? null : tax.value === undefined ? (party.data?.reverse_charge ? "reverse" : null) : tax.value;
  const preview = previewTotals(
    rows.map((r) => ({ kind: r.kind, quantity: r.quantity, price: r.price, discount: r.discount, tax: r.tax, service: untaxedMode(taxCase) === "supply" && r.service })),
    f.discount,
    smallBusiness,
    taxCase !== null,
  );

  const base = `/api/rechnungen/invoices/${existing?.id}`;
  const save = useRechnungenMutation((body: InvoiceInput) =>
    editing ? http.patch<Invoice>(base, body) : http.post<Invoice>("/api/rechnungen/invoices", body),
  );
  const finalize = useRechnungenMutation(() => http.post<Invoice>(`${base}/finalize`));
  const cancel = useRechnungenMutation(() => http.post<Invoice>(`${base}/cancel`));
  const correct = useRechnungenMutation(() => http.post<Invoice>(`${base}/credit-note`));
  const remove = useRechnungenMutation(() => http.del(base));
  const saveNotes = useRechnungenMutation((notes: string | null) => http.patch<Invoice>(base, { notes }));

  function payload(): InvoiceInput {
    return {
      ...(editing ? {} : { kind: f.kind }),
      party_id: f.party_id,
      contact_id: f.contact_id || null,
      invoice_date: f.invoice_date,
      service_date: f.service_date || (editing ? f.invoice_date : undefined),
      service_date_end: f.service_date_end || null,
      payment_terms_days: f.terms === "" ? undefined : Number(f.terms),
      due_date: dueTouched && f.due_date ? f.due_date : undefined,
      ...skontoPayload(f, editing),
      customer_reference: orNull(f.customer_reference),
      einvoice_format: f.einvoice_format || null,
      leitweg_id: orNull(f.leitweg_id),
      subject: orNull(f.subject),
      intro: orNull(f.intro),
      closing: orNull(f.closing),
      discount_percent: fromInput(f.discount) ?? "0",
      // neu und Kunde noch nicht geladen: weglassen, dann setzt die API die Vorgabe des Kunden
      tax_case: tax.value === undefined && !existing && !party.data ? undefined : taxCase,
      tax_reason: taxCase === "exempt" ? orNull(tax.reason) : null,
      notes: orNull(f.notes),
      custom: customPayload(fields.data, customEdits, existing?.custom, !editing),
      lines: linesPayload(rows).map((line, i) => ({ ...line, id: rows[i]?.id })),
      advance_ids: f.kind === "final" ? advanceIds : [],
    };
  }

  function fail(err: unknown) {
    if (!(err instanceof ApiError)) throw err;
    setErrors(err.fields);
    setMessage(err.message);
    // Tab mit dem ersten fehlerhaften Feld öffnen
    const first = Object.keys(err.fields)[0];
    if (first) selectTab(tabOfField(first));
  }

  async function submit(e?: FormEvent): Promise<Invoice | null> {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    if (!f.party_id) {
      setErrors({ party_id: "Bitte einen Kunden wählen" });
      selectTab("details");
      return null;
    }
    try {
      const inv = await save.mutateAsync(payload());
      // Stand der API übernehmen (Artikelpreise mit Staffel, Fälligkeit, bereinigte Texte)
      setF(fromInvoice(inv));
      setRows(inv.lines.map(lineRowFromLine));
      setTax({ value: inv.tax_case, reason: inv.tax_reason ?? "" });
      setAdvanceIds(inv.deductions.map((d) => d.advance_id));
      setCustomEdits({});
      setDueTouched(customDue(inv));
      setTouched(false);
      if (!editing) {
        allowNext();
        navigate(`/rechnungen/${inv.id}`, { replace: true });
      }
      return inv;
    } catch (err) {
      fail(err);
      return null;
    }
  }

  /** Ungespeicherte Änderungen vor Vorschau, Festschreiben und Versand speichern. */
  async function saveFirst(): Promise<boolean> {
    if (!touched || readOnly) return true;
    return (await submit()) !== null;
  }

  async function run(action: () => Promise<unknown>) {
    setMessage(null);
    try {
      await action();
    } catch (err) {
      fail(err);
    }
  }

  /** Speichern im Kopf: Entwurf ganz, festgeschriebene Rechnung nur die Notizen. */
  function onSave() {
    if (draft) void submit();
    else
      void run(async () => {
        const inv = await saveNotes.mutateAsync(orNull(f.notes));
        setF((s) => ({ ...s, notes: inv.notes ?? "" }));
        setTouched(false);
      });
  }

  const doFinalize = () =>
    run(async () => {
      const ok = await dialog.confirm({
        title: "Rechnung festschreiben?",
        message: "Sie bekommt ihre Nummer und ist danach unveränderbar; Korrektur nur per Storno oder Rechnungskorrektur.",
        confirmLabel: "Festschreiben",
      });
      if (!ok || !(await saveFirst())) return;
      await finalize.mutateAsync(undefined);
    });
  const doCancel = () =>
    run(async () => {
      const ok = await dialog.confirm({
        title: "Storno-Beleg erzeugen?",
        message: "Die Rechnung wird damit aufgehoben; das lässt sich nicht rückgängig machen.",
        confirmLabel: "Stornieren",
        danger: true,
      });
      if (!ok) return;
      const storno = await cancel.mutateAsync(undefined);
      allowNext();
      navigate(`/rechnungen/${storno.id}`);
    });
  const doCorrect = () =>
    run(async () => {
      const credit = await correct.mutateAsync(undefined);
      allowNext();
      navigate(`/rechnungen/${credit.id}`);
    });
  const doPreview = () =>
    run(async () => {
      if (!(await saveFirst())) return;
      saveBlob(await http.blob(`${base}/preview`), pdfFilename({ kind: f.kind, number: null }));
    });
  const doDownload = () =>
    run(async () => existing && saveBlob(await http.blob(`${base}/pdf`), pdfFilename(existing)));
  const doDelete = () =>
    run(async () => {
      const ok = await dialog.confirm({ title: "Entwurf endgültig löschen?", confirmLabel: "Löschen", danger: true });
      if (!ok) return;
      await remove.mutateAsync(undefined);
      allowNext();
      navigate("/rechnungen", { replace: true });
    });
  async function startSend() {
    if (!(await saveFirst())) return;
    setSending(true);
  }

  const busy = save.isPending || finalize.isPending || cancel.isPending || correct.isPending;
  const contacts = party.data?.contacts ?? [];
  const cancellable = !!existing && !draft && status !== "cancelled" && existing.kind !== "cancellation";
  const correctable = !!existing && !draft && status !== "cancelled" && CORRECTABLE.includes(existing.kind);
  const gross = existing && !live ? Number(existing.total_gross) : preview.gross;
  const format = effectiveFormat(f.einvoice_format, party.data?.invoice_format, einvoiceStatus.data?.default_format);
  const reversal = f.kind === "cancellation" || f.kind === "credit_note";

  // ---------- Kopf ----------
  const figures: Figure[] = [{ label: taxCase ? "Netto" : "Brutto", value: formatMoney(gross) }];
  if (existing && !draft && !reversal) {
    const open = existing.status === "open" || existing.status === "partial" ? openAmount(existing) : 0;
    figures.push({ label: "Offen", value: formatMoney(open), tone: existing.overdue ? "warn" : open === 0 ? "good" : undefined });
    figures.push({ label: "Fällig", value: formatDate(existing.due_date), tone: existing.overdue ? "warn" : undefined });
  } else if (!reversal && dueShown) {
    figures.push({ label: "Fällig", value: formatDate(dueShown) });
  }

  const actions = existing && (
    <>
      {draft && canWrite && (
        <>
          <Button variant="ghost" onClick={doDelete} disabled={busy}>
            <Trash2 size={15} aria-hidden="true" /> Löschen
          </Button>
          <Button variant="ghost" onClick={doPreview} disabled={busy}>
            <FileDown size={15} aria-hidden="true" /> Vorschau
          </Button>
          <Button onClick={doFinalize} disabled={busy}>
            <Lock size={15} aria-hidden="true" /> Festschreiben
          </Button>
        </>
      )}
      {!draft && (
        <Button variant="ghost" onClick={doDownload} disabled={busy}>
          <FileDown size={15} aria-hidden="true" /> PDF
        </Button>
      )}
      {correctable && canWrite && (
        <Button variant="ghost" onClick={doCorrect} disabled={busy}>
          <FilePen size={15} aria-hidden="true" /> Rechnungskorrektur
        </Button>
      )}
      {cancellable && canCancel && (
        <Button variant="ghost" onClick={doCancel} disabled={busy}>
          <XCircle size={15} aria-hidden="true" /> Stornieren
        </Button>
      )}
      {canWrite && (
        <Button variant={draft ? "secondary" : "primary"} onClick={startSend} disabled={busy}>
          <Send size={15} aria-hidden="true" /> Senden …
        </Button>
      )}
    </>
  );

  // ---------- Tab „Angaben“ ----------
  const details = (
    <>
      {existing && !draft && (
        <p className="m-0 border border-line bg-head px-3.5 py-2.5 text-muted">
          {existing.legacy ? "Altbeleg, übernommen" : `Festgeschrieben am ${formatDate(existing.finalized_at)}`} und
          unveränderbar; Korrektur nur per Storno oder Rechnungskorrektur. Notizen bleiben änderbar.
          {existing.sent_at && ` Versendet am ${formatDate(existing.sent_at)}.`}
          {existing.cancelled_at && ` Storniert am ${formatDate(existing.cancelled_at)}.`}
          {existing.pdf_sha256 && (
            <span className="block font-mono text-[11.5px] text-faint">SHA-256 des PDFs: {existing.pdf_sha256}</span>
          )}
        </p>
      )}
      {!editing && f.party_id && rows.length === 0 && <OrdersOfParty partyId={f.party_id} />}
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <fieldset disabled={readOnly} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
          <Card className="flex flex-col gap-4">
            <CardTitle title="Kunde und Angaben" />
            {!editing && (
              <div className="w-[260px]">
                <Field label="Art" error={errors.kind}>
                  {(id) => (
                    <Select id={id} value={f.kind} onChange={(e) => set("kind", e.target.value as Kind)}>
                      {NEW_KINDS.map((k) => (
                        <option key={k} value={k}>
                          {KIND_LABEL[k]}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
            )}
            <div className="grid items-start gap-3 md:grid-cols-2">
              <PartyPicker
                label="Kunde"
                only="customer"
                value={f.party_id ? { id: f.party_id, display_name: party.data?.display_name ?? f.party_name } : null}
                onChange={(p) => {
                  setF((s) => ({ ...s, party_id: p?.id ?? "", party_name: p?.display_name ?? "", contact_id: "", terms: "" }));
                  setTax({ value: undefined, reason: "" });
                  setAdvanceIds([]);
                  touch();
                }}
                error={errors.party_id}
                disabled={readOnly}
              />
              <Field label="Ansprechpartner" error={errors.contact_id}>
                {(id) => (
                  <Select id={id} {...text("contact_id")} disabled={!f.party_id || readOnly}>
                    <option value="">–</option>
                    {contacts.map((c) => (
                      <option key={c.id} value={c.id}>
                        {[c.first_name, c.last_name].filter(Boolean).join(" ")}
                        {c.is_primary ? " (Haupt)" : ""}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </div>
            <div className="grid items-start gap-3 md:grid-cols-[170px_170px_170px_150px_170px]">
              <Field label="Rechnungsdatum" error={errors.invoice_date}>
                {(id) => <Input id={id} type="date" {...text("invoice_date")} />}
              </Field>
              <Field label="Leistungsdatum" error={errors.service_date} hint={f.service_date ? undefined : "leer: Rechnungsdatum"}>
                {(id) => <Input id={id} type="date" {...text("service_date")} />}
              </Field>
              <Field label="Leistung bis" error={errors.service_date_end} hint="bei Zeiträumen">
                {(id) => <Input id={id} type="date" {...text("service_date_end")} />}
              </Field>
              <Field
                label="Zahlungsziel Tage"
                error={errors.payment_terms_days}
                hint={f.terms === "" && termsDays !== null ? `vom Kunden: ${termsDays}` : undefined}
              >
                {(id) => <Input id={id} inputMode="numeric" {...text("terms")} />}
              </Field>
              <Field label="Fällig am" error={errors.due_date}>
                {(id) => (
                  <Input
                    id={id}
                    type="date"
                    value={dueShown}
                    onChange={(e) => {
                      set("due_date", e.target.value);
                      setDueTouched(true);
                    }}
                  />
                )}
              </Field>
            </div>
            {!reversal && (
              <div className="grid items-start gap-3 md:grid-cols-[170px_170px_1fr]">
                <Field
                  label="Skonto %"
                  error={errors.skonto_percent}
                  hint={!editing && f.skonto === "" && f.skonto_days === "" ? "leer: vom Kunden bzw. Standard" : undefined}
                >
                  {(id) => <Input id={id} inputMode="decimal" {...text("skonto")} />}
                </Field>
                <Field label="Skontofrist Tage" error={errors.skonto_days} hint="ab Rechnungsdatum">
                  {(id) => <Input id={id} inputMode="numeric" {...text("skonto_days")} />}
                </Field>
                {existing?.skonto_amount && existing.skonto_until && !live && (
                  <p className="m-0 self-center text-muted">
                    Bei Zahlung bis {formatDate(existing.skonto_until)}: {formatMoney(existing.skonto_amount)} Skonto
                  </p>
                )}
              </div>
            )}
            <div className="grid items-start gap-3 md:grid-cols-2">
              <Field label="E-Rechnungsformat" error={errors.einvoice_format}>
                {(id) => (
                  <Select
                    id={id}
                    value={f.einvoice_format}
                    onChange={(e) => set("einvoice_format", e.target.value as EInvoiceFormat | "")}
                  >
                    <option value="">{partyFormatLabel(party.data?.invoice_format, einvoiceStatus.data?.default_format)}</option>
                    <option value="pdf">Nur PDF (keine E-Rechnung)</option>
                    <option value="zugferd">ZUGFeRD (PDF mit XML)</option>
                    <option value="xrechnung">XRechnung (XML und PDF)</option>
                  </Select>
                )}
              </Field>
              <Field
                label="Leitweg-ID (abweichend)"
                error={errors.leitweg_id}
                hint={party.data?.leitweg_id ? `leer: vom Kunden (${party.data.leitweg_id})` : "z. B. andere Dienststelle"}
              >
                {(id) => <Input id={id} {...text("leitweg_id")} maxLength={50} />}
              </Field>
            </div>
            <div className="grid items-start gap-3 md:grid-cols-2">
              <Field label="Bestellnummer des Kunden" error={errors.customer_reference}>
                {(id) => <Input id={id} {...text("customer_reference")} maxLength={100} />}
              </Field>
              <Field label="Betreff" error={errors.subject}>
                {(id) => <Input id={id} {...text("subject")} maxLength={200} />}
              </Field>
            </div>
          </Card>

          <Card className="flex flex-col gap-3">
            <CardTitle title="Texte" sub="Einleitung vor und Schlusstext nach den Positionen" />
            <div className="grid items-start gap-3 md:grid-cols-[1fr_220px]">
              <Field label="Einleitung" error={errors.intro}>
                {(id) => <Textarea id={id} rows={3} {...text("intro")} />}
              </Field>
              {!readOnly && (
                <div className="md:pt-6">
                  <TextPicker texts={texts} kind="intro" onPick={(t) => set("intro", t)} />
                </div>
              )}
            </div>
            <div className="grid items-start gap-3 md:grid-cols-[1fr_220px]">
              <Field label="Schlusstext" error={errors.closing}>
                {(id) => <Textarea id={id} rows={3} {...text("closing")} />}
              </Field>
              {!readOnly && (
                <div className="md:pt-6">
                  <TextPicker texts={texts} kind="closing" onPick={(t) => set("closing", t)} />
                </div>
              )}
            </div>
          </Card>

          {fields.data && fields.data.length > 0 && (
            <CustomFieldCards
              definitions={fields.data}
              edits={customEdits}
              base={existing?.custom}
              creating={!editing}
              onEdit={(key, v) => {
                setCustomEdits((s) => ({ ...s, [key]: v }));
                touch();
              }}
              errors={errors}
            />
          )}
        </fieldset>

        {/* Notizen bleiben auch bei festgeschriebenen Rechnungen änderbar (Speichern im Kopf) */}
        <Card className="flex flex-col gap-3">
          <Field label="Interne Notizen" error={errors.notes} hint="erscheinen nicht auf der Rechnung">
            {(id) => <Textarea id={id} rows={2} {...text("notes")} disabled={!canWrite} />}
          </Field>
        </Card>
        {draft && settings && !settings.has_iban && (
          <p className="m-0 text-[12.5px] text-muted">Ohne IBAN in den Firmendaten erscheint kein GiroCode.</p>
        )}
      </form>
    </>
  );

  // ---------- Tab „Positionen“ ----------
  const positions = (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={readOnly} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        {!smallBusiness && (
          <TaxCaseCard
            value={taxCase}
            reason={tax.reason}
            onChange={(value, reason) => {
              setTax({ value, reason });
              touch();
            }}
            party={party.data}
            errors={errors}
            readOnly={readOnly || reversal}
          />
        )}
        <LinesEditor
          rows={rows}
          onChange={(next) => {
            setRows(next);
            touch();
          }}
          totals={existing && !live ? existing.lines.map((l) => (l.total_gross === null ? null : Number(l.total_gross))) : preview.lineTotals}
          errors={errors}
          itemSearch={ITEM_SEARCH}
          texts={texts.filter((t) => t.kind === "line")}
          readOnly={readOnly}
          untaxed={untaxedMode(taxCase)}
        />
        <Card className="flex flex-col gap-3">
          <CardTitle title="Summen" sub={touched ? "Vorschau; verbindlich nach dem Speichern" : undefined} />
          <div className="grid items-start gap-3 md:grid-cols-[180px_1fr]">
            <Field label="Gesamtrabatt %" error={errors.discount_percent}>
              {(id) => <Input id={id} inputMode="decimal" {...text("discount")} />}
            </Field>
            {existing && !live ? (
              <LineTotals
                linesGross={existing.lines_gross}
                discountAmount={existing.discount_amount}
                gross={existing.total_gross}
                vats={existing.vat_groups}
                smallBusiness={smallBusiness}
                untaxed={taxCase !== null}
              />
            ) : (
              <LineTotals
                linesGross={preview.linesGross}
                discountAmount={preview.discountAmount}
                gross={preview.gross}
                vats={preview.vats}
                smallBusiness={smallBusiness}
                untaxed={taxCase !== null}
              />
            )}
          </div>
        </Card>
        {f.kind === "final" && f.party_id && (
          <DeductionsCard
            partyId={f.party_id}
            selected={advanceIds}
            current={existing?.deductions ?? []}
            readOnly={readOnly}
            gross={gross}
            onChange={(ids) => {
              setAdvanceIds(ids);
              touch();
            }}
            error={errors.advance_ids}
          />
        )}
      </fieldset>
    </form>
  );

  const moduleTabs = useSlotTabs("rechnungen.invoice", existing?.id ?? "");
  const tabs: DetailTab[] = [
    { key: "details", label: "Angaben", render: () => details },
    {
      key: "lines",
      label: "Positionen",
      count: rows.filter((r) => r.kind === "item" || r.kind === "free").length,
      render: () => positions,
    },
    {
      key: "payments",
      label: "Zahlungen",
      count: existing?.payments.length,
      hidden: !existing || draft,
      render: () => existing && <PaymentsCard key={existing.updated_at} invoice={existing} />,
    },
    {
      key: "dunning",
      label: "Mahnungen",
      count: existing?.dunnings.length,
      hidden: !existing || draft || reversal,
      render: () => existing && <DunningCard invoice={existing} />,
    },
    {
      key: "einvoice",
      label: "E-Rechnung & Dateien",
      count: existing && existing.files.length + existing.proofs.length,
      hidden: !existing,
      render: () =>
        existing && (
          <div className="flex flex-col gap-4">
            <ProofsCard invoice={existing} />
            <EInvoiceCard invoice={existing} beforeCheck={saveFirst} />
          </div>
        ),
    },
    ...(existing ? moduleTabs : []),
    {
      key: "flow",
      label: "Belegfluss",
      hidden: !existing,
      render: () => existing && <FlowTab kind="rechnungen.invoice" id={existing.id} />,
    },
    {
      key: "history",
      label: "Verlauf",
      hidden: !existing || !canHistory,
      render: () => existing && <HistoryCard entityType={ENTITY} entityId={existing.id} />,
    },
  ];
  const [, selectTab] = useDetailTab(tabs);

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/rechnungen", label: "Rechnungen" }}
        number={existing?.number}
        title={existing ? `${kindLabel(existing)} an ${existing.party_name}` : "Neue Rechnung"}
        badges={
          <div className="flex flex-wrap items-center gap-2">
            {existing && <StatusBadge invoice={existing} />}
            {format && !reversal && <Badge tone={format === "pdf" ? "neutral" : "info"}>{EINVOICE_LABEL[format]}</Badge>}
            {existing && existing.dunning_level > 0 && <Badge tone="warn">{existing.dunning_level}. Mahnstufe</Badge>}
            {existing?.proof_needed && existing.proofs.length === 0 && <Badge tone="warn">Nachweis fehlt</Badge>}
            {existing?.dunning_block && <Badge tone="warn">Mahnsperre</Badge>}
            {existing && <References invoice={existing} />}
          </div>
        }
        figures={figures}
        actions={actions}
        dirty={dirty || (canWrite && !editing)}
        saving={save.isPending || saveNotes.isPending}
        onSave={canWrite ? onSave : undefined}
        saveLabel={editing ? "Speichern" : "Anlegen"}
      />
      {existing && <FlowBar kind="rechnungen.invoice" id={existing.id} />}
      {sending && existing && (
        <SendCard invoice={existing} party={party.data} contactId={f.contact_id || null} onClose={() => setSending(false)} />
      )}
      <ErrorBox message={message} />
      <DetailTabs label="Bereiche der Rechnung" tabs={tabs} />
    </div>
  );
}
