import { Check, Pencil, Plus, QrCode, Trash2, XCircle } from "lucide-react";
import { type FormEvent, type ReactNode, useMemo, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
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
  IconButton,
  Input,
  Link,
  Notices,
  PartyPicker,
  Segmented,
  Select,
  Textarea,
  toInput,
  useCan,
  useDetailTab,
  useDialog,
  useMe,
  useNavigate,
  useParams,
  useSlotTabs,
  useUnsavedChanges,
} from "@auvo/core";

import { AccountPicker } from "./AccountPicker";
import {
  BASE,
  type Invoice,
  KIND_LABEL,
  type Kind,
  type LineDraft,
  lineAmount,
  NOTICES,
  PAID_WITH_LABEL,
  type PaidWith,
  SOURCE_LABEL,
  type TaxCaseChange,
  taxPreview,
  useEiMutation,
  useInvoice,
} from "./api";
import { Checks, FilesCard, RecognizedSupplier } from "./InvoiceParts";
import { ItemPicker } from "./ItemPicker";
import { PaymentsCard } from "./PaymentsCard";
import { IbanCheck, TransferCard } from "./Transfer";
import { previewFile } from "./preview";
import { StatusBadge } from "./StatusBadge";
import { TaxCaseHint, TaxCasePicker } from "./TaxCase";

const ENTITY = "eingangsrechnungen.invoice";
const RATES = ["19", "7", "0"];
const EMPTY_LINE: LineDraft = { name: "", quantity: "1", unit_price: "", tax_rate: "19" };

/** Position ohne Umsatzsteuer (0 %)? */
const isZero = (rate: string) => Number(fromInput(rate) ?? "0") === 0;

type Form = {
  kind: Kind;
  party_id: string | null;
  party_label: string;
  supplier_name: string;
  supplier_number: string;
  invoice_date: string;
  service_date: string;
  service_date_end: string;
  due_date: string;
  skonto_percent: string;
  skonto_days: string;
  prices_gross: boolean;
  iban: string;
  payment_reference: string;
  notes: string;
  paid_with: PaidWith | null; // Kleinbeleg, schon bezahlt
  lines: LineDraft[];
  vat: Record<string, string>; // Steuer laut Beleg je Satz (leer = gerechnet)
};

export function toForm(x: Invoice | null): Form {
  const lines = x?.lines.length
    ? x.lines.map((l) => ({
        name: l.name,
        quantity: toInput(l.quantity),
        unit_price: toInput(l.unit_price),
        tax_rate: toInput(l.tax_rate),
        supplier_item_number: l.supplier_item_number,
        unit: l.unit,
        gtin: l.gtin,
        item_id: l.item_id,
        no_item: l.no_item,
        item_source: l.item_source,
        item_label: l.item_label,
        account: l.account,
        account_source: l.account_source,
        account_label: l.account_label,
        tax_case: l.tax_case,
        case_rate: l.case_rate && toInput(l.case_rate),
      }))
    : [{ ...EMPTY_LINE }];
  // gespeicherte Steuer nur übernehmen, wenn sie von der gerechneten abweicht (also vom Beleg stammt)
  const vat: Record<string, string> = {};
  if (x) {
    const computed = taxPreview(lines, x.prices_gross, {});
    for (const t of x.taxes) {
      const c = computed.find((r) => r.rate === Number(t.tax_rate));
      if (c && c.computed !== Number(t.vat)) vat[String(c.rate)] = toInput(t.vat);
    }
  }
  return {
    kind: x?.kind ?? "invoice",
    party_id: x?.party_id ?? null,
    party_label: x?.party_id ? x.supplier : "",
    supplier_name: x?.party_id ? "" : (x?.supplier_name ?? ""),
    supplier_number: x?.supplier_number ?? "",
    invoice_date: x?.invoice_date ?? "",
    service_date: x?.service_date ?? "",
    service_date_end: x?.service_date_end ?? "",
    due_date: x?.due_date ?? "",
    skonto_percent: toInput(x?.skonto_percent),
    skonto_days: x?.skonto_days ? String(x.skonto_days) : "",
    prices_gross: x?.prices_gross ?? false,
    iban: x?.iban ?? "",
    payment_reference: x?.payment_reference ?? "",
    notes: x?.notes ?? "",
    paid_with: x?.paid_with ?? null,
    lines,
    vat,
  };
}

const orNull = (v: string) => (v.trim() ? v.trim() : null);

function payload(f: Form, given: Record<string, number | undefined>, withAccounts: boolean) {
  return {
    kind: f.kind,
    party_id: f.party_id,
    supplier_name: f.party_id ? null : orNull(f.supplier_name),
    supplier_number: orNull(f.supplier_number),
    invoice_date: orNull(f.invoice_date),
    service_date: orNull(f.service_date),
    service_date_end: orNull(f.service_date_end),
    due_date: orNull(f.due_date),
    skonto_percent: fromInput(f.skonto_percent),
    skonto_days: f.skonto_days ? Number(f.skonto_days) : null,
    prices_gross: f.prices_gross,
    iban: orNull(f.iban),
    payment_reference: orNull(f.payment_reference),
    notes: orNull(f.notes),
    ...(f.paid_with ? { paid_with: f.paid_with } : {}),
    lines: f.lines
      .filter((l) => l.name.trim() || l.unit_price.trim())
      .map((l) => ({
        name: l.name,
        quantity: fromInput(l.quantity) ?? "1",
        unit_price: fromInput(l.unit_price),
        tax_rate: fromInput(l.tax_rate) ?? "0",
        supplier_item_number: l.supplier_item_number ?? null,
        unit: l.unit ?? null,
        gtin: l.gtin ?? null,
        item_id: l.item_id ?? null,
        no_item: l.no_item ?? false,
        item_source: l.item_source ?? null,
        // ohne das Modul Buchhaltung keine Konten senden (sie würden abgelehnt)
        tax_case: l.tax_case ?? null,
        case_rate: l.case_rate ? Number(fromInput(l.case_rate)) : null,
        ...(withAccounts ? { account: l.account ?? null, account_source: l.account_source ?? null } : {}),
      })),
    taxes: Object.entries(given)
      .filter(([, v]) => v !== undefined)
      .map(([rate, vat]) => ({ tax_rate: rate, vat: String(vat) })),
  };
}

/** Fehlerfelder im Tab „Positionen“; alle anderen (außer der Datei) im Tab „Angaben“. */
export function tabOfField(field: string): "lines" | "details" {
  return field.startsWith("lines") || field.startsWith("taxes") || field === "prices_gross" ? "lines" : "details";
}

/** Seite eines Belegs: /eingangsrechnungen/neu oder /eingangsrechnungen/:id. */
export function InvoicePage() {
  const { id } = useParams();
  const invoice = useInvoice(id);
  if (!id) return <InvoiceEditor key="neu" existing={null} />;
  if (invoice.isError) return <ErrorBox message={invoice.error.message} />;
  if (!invoice.data) return <p className="text-muted">Lädt …</p>;
  return <InvoiceEditor key={id} existing={invoice.data} />;
}

function InvoiceEditor({ existing }: { existing: Invoice | null }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const canWrite = useCan("eingangsrechnungen.write");
  const canPay = useCan("eingangsrechnungen.pay");
  const [transferOpen, setTransferOpen] = useState(false);
  const canHistory = useCan("audit.view");
  const draft = !existing || existing.status === "draft";
  const editable = draft && canWrite;
  const [f, setF] = useState<Form>(() => toForm(existing));
  const me = useMe();
  const itemsEnabled = existing ? existing.items_enabled : !!me.data?.modules.includes("artikel");
  const accountsEnabled = existing ? existing.accounts_enabled : !!me.data?.modules.includes("buchhaltung");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  const [newFile, setNewFile] = useState<File | null>(null);
  const [selected, setSelected] = useState<string | null>(existing ? (previewFile(existing.files)?.id ?? null) : null);
  // Entwürfe haben einen eigenen Platz (seit 0.73): nicht jedes Modul kann schon mit ihnen umgehen
  const moduleTabs = useSlotTabs(existing?.status === "draft" ? "eingangsrechnungen.draft" : "eingangsrechnungen.invoice", existing?.id ?? "");

  const given = useMemo(() => {
    const out: Record<string, number | undefined> = {};
    for (const [rate, v] of Object.entries(f.vat)) {
      const n = Number(fromInput(v) ?? "");
      if (v.trim() && Number.isFinite(n)) out[rate] = n;
    }
    return out;
  }, [f.vat]);
  const taxes = taxPreview(f.lines, f.prices_gross, given);
  const net = taxes.reduce((s, t) => s + t.net, 0);
  const vat = taxes.reduce((s, t) => s + t.vat, 0);

  const save = useEiMutation((body: unknown) =>
    existing ? http.patch<Invoice>(`${BASE}/invoices/${existing.id}`, body) : http.post<Invoice>(`${BASE}/invoices`, body),
  );
  const upload = useEiMutation(({ id, file }: { id: string; file: File }) => {
    const form = new FormData();
    form.append("file", file);
    return http.upload<Invoice>(`${BASE}/invoices/${id}/files`, form);
  });
  const book = useEiMutation((id: string) => http.post<Invoice>(`${BASE}/invoices/${id}/book`));
  const remove = useEiMutation((id: string) => http.del(`${BASE}/invoices/${id}`));
  const saveNotes = useEiMutation((body: unknown) => http.put<Invoice>(`${BASE}/invoices/${existing?.id}/notes`, body));
  const cancel = useEiMutation((body: unknown) => http.post<Invoice>(`${BASE}/invoices/${existing?.id}/cancel`, body));
  const changeDueDate = useEiMutation((body: { due_date: string; reason: string | null }) =>
    http.put<Invoice>(`${BASE}/invoices/${existing?.id}/due-date`, body),
  );
  const changeAccount = useEiMutation((body: { position: number; account: string }) =>
    http.put<Invoice>(`${BASE}/invoices/${existing?.id}/accounts`, { lines: [body] }),
  );
  const changeTaxCases = useEiMutation((lines: ({ position: number } & TaxCaseChange)[]) =>
    http.put<Invoice>(`${BASE}/invoices/${existing?.id}/tax-cases`, {
      lines: lines.map((l) => ({ ...l, case_rate: l.case_rate ? Number(fromInput(l.case_rate)) : null })),
    }),
  );

  // Gebucht: nur die Notiz ist noch änderbar (Konten und Steuerschuld werden sofort gespeichert)
  const notesDirty = !!existing && f.notes !== (existing.notes ?? "");
  const dirty = canWrite && (draft ? touched || !!newFile : notesDirty);
  const { allowNext } = useUnsavedChanges(dirty);

  function set<K extends keyof Form>(key: K, value: Form[K]) {
    setF((old) => ({ ...old, [key]: value }));
    setTouched(true);
  }
  function setLine(i: number, changes: Partial<LineDraft>) {
    setF((old) => ({ ...old, lines: old.lines.map((l, j) => (j === i ? { ...l, ...changes } : l)) }));
    setTouched(true);
  }

  /** Vorschlag zur Steuerschuld für alle Positionen mit 0 % ohne Angabe */
  function acceptTaxCase({ tax_case, case_rate }: TaxCaseChange) {
    setF((old) => ({
      ...old,
      lines: old.lines.map((l) =>
        isZero(l.tax_rate) && !l.tax_case ? { ...l, tax_case, case_rate: case_rate && toInput(case_rate) } : l,
      ),
    }));
    setTouched(true);
  }

  function fail(err: unknown) {
    if (!(err instanceof ApiError)) throw err;
    setErrors(err.fields);
    setMessage(err.message);
    // Tab mit dem ersten fehlerhaften Feld öffnen (die Datei steht neben den Tabs)
    const first = Object.keys(err.fields).find((k) => k !== "file");
    if (first) selectTab(tabOfField(first));
  }

  /** Vom Server vorbelegte Artikel und Konten ins Formular übernehmen (Eingaben bleiben). */
  function takeAssignments(saved: Invoice) {
    setF((old) => {
      const filled = old.lines.filter((l) => l.name.trim() || l.unit_price.trim());
      if (filled.length !== saved.lines.length) return old;
      return {
        ...old,
        lines: filled.map((l, i) => {
          const s = saved.lines[i];
          return {
            ...l,
            item_id: s.item_id,
            no_item: s.no_item,
            item_source: s.item_source,
            item_label: s.item_label,
            account: s.account,
            account_source: s.account_source,
            account_label: s.account_label,
          };
        }),
      };
    });
  }

  async function submit(e?: FormEvent): Promise<boolean> {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const saved = await save.mutateAsync(payload(f, given, accountsEnabled));
      takeAssignments(saved);
      if (newFile) {
        await upload.mutateAsync({ id: saved.id, file: newFile });
        setNewFile(null);
      }
      setTouched(false);
      if (!existing) {
        allowNext();
        navigate(`/eingangsrechnungen/${saved.id}`, { replace: true });
      }
      return true;
    } catch (err) {
      fail(err);
      return false;
    }
  }

  async function addFile(file: File) {
    setErrors({});
    setMessage(null);
    if (!existing) {
      setNewFile(file);
      return;
    }
    try {
      const inv = await upload.mutateAsync({ id: existing.id, file });
      setSelected(inv.files.at(-1)?.id ?? null);
    } catch (err) {
      fail(err);
    }
  }

  async function run(action: () => Promise<unknown>) {
    setErrors({});
    setMessage(null);
    try {
      await action();
    } catch (err) {
      fail(err);
    }
  }

  /** Speichern im Kopf: Entwurf ganz, gebuchter Beleg nur die Notiz. */
  function onSave() {
    if (draft) void submit();
    else void run(() => saveNotes.mutateAsync({ notes: orNull(f.notes) }));
  }

  const doBook = () =>
    run(async () => {
      if (!existing) return;
      // erst speichern, dann buchen: der Stand im Formular gilt
      await save.mutateAsync(payload(f, given, accountsEnabled));
      setTouched(false);
      await book.mutateAsync(existing.id);
    });
  const doDelete = () =>
    run(async () => {
      if (!existing) return;
      const ok = await dialog.confirm({
        title: "Entwurf löschen?",
        message: "Der Entwurf wird mit allen Dateien gelöscht.",
        confirmLabel: "Löschen",
        danger: true,
      });
      if (!ok) return;
      await remove.mutateAsync(existing.id);
      allowNext();
      navigate("/eingangsrechnungen");
    });
  const doCancel = () =>
    run(async () => {
      const reason = await dialog.prompt({
        title: "Beleg stornieren?",
        message: "Der Beleg bleibt mit dem Grund erhalten; danach bei Bedarf neu erfassen.",
        label: "Grund (z. B. falsch erfasst)",
        minLength: 3,
        maxLength: 500,
        confirmLabel: "Stornieren",
        danger: true,
      });
      if (reason) await cancel.mutateAsync({ reason });
    });

  const busy = save.isPending || upload.isPending || book.isPending || remove.isPending || cancel.isPending;
  const credit = f.kind === "credit_note";

  // ---------- Kopf ----------
  const gross = existing && !draft ? Number(existing.total_gross) : net + vat;
  const figures: Figure[] = [{ label: "Brutto", value: formatMoney(gross) }];
  if (existing && !draft && existing.status !== "cancelled") {
    const open = Number(existing.open_amount);
    figures.push({
      label: credit ? "Offen (Gutschrift)" : "Offen",
      value: formatMoney(open),
      tone: existing.overdue ? "warn" : open === 0 ? "good" : undefined,
    });
    if (!credit && existing.due_date && open > 0)
      figures.push({ label: "Fällig", value: formatDate(existing.due_date), tone: existing.overdue ? "warn" : undefined });
    if (!credit && existing.skonto_until && open > 0)
      figures.push({ label: "Skonto bis", value: `${formatDate(existing.skonto_until)} (${formatMoney(existing.skonto_amount)})`, tone: "good" });
  }

  const payable = !!existing && existing.kind === "invoice" && !existing.paid_with && (existing.status === "open" || existing.status === "partial");
  const actions = existing && (canWrite || canPay) && (
    <>
      {canPay && payable && (
        <Button
          variant="ghost"
          onClick={() => {
            setTransferOpen(true);
            selectTab("payments");
          }}
        >
          <QrCode size={15} aria-hidden="true" /> Überweisung vorbereiten
        </Button>
      )}
      {canWrite && draft && (
        <>
          <Button variant="ghost" onClick={doDelete} disabled={busy}>
            <Trash2 size={15} aria-hidden="true" /> Löschen
          </Button>
          <Button onClick={doBook} disabled={busy || existing.errors.length > 0}>
            <Check size={15} aria-hidden="true" /> Buchen
          </Button>
        </>
      )}
      {canWrite && !draft && existing.status !== "cancelled" && (
        <Button variant="ghost" onClick={doCancel} disabled={busy}>
          <XCircle size={15} aria-hidden="true" /> Stornieren …
        </Button>
      )}
    </>
  );

  // ---------- Tab „Angaben“ ----------
  const notesCard = (
    <Card>
      <Field label="Notiz" hint={draft ? undefined : "bleibt nach dem Buchen änderbar"} error={errors.notes}>
        {(fid) => <Textarea id={fid} value={f.notes} disabled={!canWrite} onChange={(e) => set("notes", e.target.value)} />}
      </Field>
    </Card>
  );

  const details = draft ? (
    <form onSubmit={submit} aria-label="Beleg" className="flex flex-col gap-4" noValidate>
      {/* erkannter Lieferant oder (nur beim Import) Eingabe, wenn keiner erkannt wurde */}
      {existing && !f.party_id && (existing.supplier_data || existing.source) && (
        <RecognizedSupplier
          invoice={existing}
          onAssign={(id, label) => {
            setF((old) => ({ ...old, party_id: id, party_label: label }));
            setTouched(true);
          }}
        />
      )}
      <fieldset disabled={!editable} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        <Card className="@container">
          <CardTitle title="Lieferant und Rechnung" />
          <div className="mt-3 grid grid-cols-1 items-start gap-3 @md:grid-cols-2">
            <div className="@md:col-span-2">
              <Segmented
                label="Art"
                value={f.kind}
                options={[
                  { value: "invoice", label: "Rechnung" },
                  { value: "credit_note", label: "Gutschrift" },
                ]}
                onChange={(v) => set("kind", v)}
              />
            </div>
            <div className="@md:col-span-2">
              <PartyPicker
                label="Lieferant"
                only="supplier"
                value={f.party_id ? { id: f.party_id, display_name: f.party_label } : null}
                onChange={(p) => {
                  setF((old) => ({ ...old, party_id: p?.id ?? null, party_label: p?.display_name ?? "" }));
                  setTouched(true);
                }}
                hint="aus dem Kundenstamm; fehlt er, dort als Lieferant anlegen"
                error={errors.party_id}
                disabled={!editable}
              />
            </div>
            {!f.party_id && (
              <Field
                label="Lieferant laut Beleg"
                hint="Für Kleinbeträge ohne Eintrag im Kundenstamm (z. B. Tankstelle)"
                error={errors.supplier_name}
                className="@md:col-span-2"
              >
                {(fid) => <Input id={fid} value={f.supplier_name} onChange={(e) => set("supplier_name", e.target.value)} />}
              </Field>
            )}
            <Field label="Rechnungsnummer des Lieferanten" error={errors.supplier_number}>
              {(fid) => <Input id={fid} value={f.supplier_number} onChange={(e) => set("supplier_number", e.target.value)} />}
            </Field>
            <Field label="Rechnungsdatum" error={errors.invoice_date}>
              {(fid) => <Input id={fid} type="date" value={f.invoice_date} onChange={(e) => set("invoice_date", e.target.value)} />}
            </Field>
            <Field label="Leistungsdatum" hint="leer = Rechnungsdatum" error={errors.service_date}>
              {(fid) => <Input id={fid} type="date" value={f.service_date} onChange={(e) => set("service_date", e.target.value)} />}
            </Field>
            <Field label="Leistung bis" hint="nur bei Zeiträumen" error={errors.service_date_end}>
              {(fid) => (
                <Input id={fid} type="date" value={f.service_date_end} onChange={(e) => set("service_date_end", e.target.value)} />
              )}
            </Field>
            {f.paid_with && (
              <Field
                label="Bezahlt mit"
                hint={
                  f.paid_with === "cash"
                    ? "Kleinbeleg: gilt mit dem Buchen als bezahlt"
                    : "Kleinbeleg: bleibt offen, bis die Zahlung im Kontoauszug zugeordnet ist"
                }
                error={errors.paid_with}
                className="@md:col-span-2"
              >
                {(fid) => (
                  <Select id={fid} value={f.paid_with ?? ""} onChange={(e) => set("paid_with", e.target.value as PaidWith)}>
                    {(Object.keys(PAID_WITH_LABEL) as PaidWith[]).map((k) => (
                      <option key={k} value={k}>
                        {PAID_WITH_LABEL[k]}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            {!credit && !f.paid_with && (
              <>
                <Field label="Fällig am" hint="leer = Rechnungsdatum" error={errors.due_date}>
                  {(fid) => <Input id={fid} type="date" value={f.due_date} onChange={(e) => set("due_date", e.target.value)} />}
                </Field>
                <div className="grid grid-cols-2 items-start gap-3">
                  <Field label="Skonto %" error={errors.skonto_percent}>
                    {(fid) => (
                      <Input id={fid} inputMode="decimal" value={f.skonto_percent} onChange={(e) => set("skonto_percent", e.target.value)} />
                    )}
                  </Field>
                  <Field label="Skonto Tage" error={errors.skonto_days}>
                    {(fid) => (
                      <Input
                        id={fid}
                        inputMode="numeric"
                        value={f.skonto_days}
                        onChange={(e) => set("skonto_days", e.target.value.replace(/\D/g, ""))}
                      />
                    )}
                  </Field>
                </div>
                <Field label="IBAN des Lieferanten" hint="für die Überweisung" error={errors.iban}>
                  {(fid) => <Input id={fid} value={f.iban} onChange={(e) => set("iban", e.target.value)} />}
                </Field>
                <Field label="Verwendungszweck" error={errors.payment_reference}>
                  {(fid) => (
                    <Input id={fid} value={f.payment_reference} onChange={(e) => set("payment_reference", e.target.value)} />
                  )}
                </Field>
              </>
            )}
          </div>
          {errors.values && <ErrorBox message={errors.values} />}
        </Card>
      </fieldset>
      {notesCard}
      {existing && <Checks invoice={existing} />}
    </form>
  ) : (
    existing && (
      <>
        <BookedDetails
          invoice={existing}
          dueDateEditable={canWrite && existing.status !== "cancelled" && !existing.paid_with}
          onDueDate={async (due_date, reason) => {
            await changeDueDate.mutateAsync({ due_date, reason });
          }}
        />
        {existing.warnings.length > 0 && <Checks invoice={{ ...existing, errors: [] }} />}
        {notesCard}
      </>
    )
  );

  // ---------- Tab „Positionen“ ----------
  const suggestion = existing?.tax_case_suggestion;
  const positions = draft ? (
    <form onSubmit={submit} aria-label="Positionen" noValidate>
      <fieldset disabled={!editable} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        <Card>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <CardTitle title="Positionen" sub="Beträge wie auf dem Beleg; eine Position je Steuersatz genügt." />
            <Checkbox label="Preise brutto (Kassenbon)" checked={f.prices_gross} onChange={(e) => set("prices_gross", e.target.checked)} />
          </div>
          <div className="@container mt-3 flex flex-col gap-2">
            {f.lines.map((l, i) => (
              <div
                key={i}
                className="grid grid-cols-[56px_minmax(0,1fr)_76px_auto_32px] items-start gap-2 border-t border-line-soft pt-2 first:border-0 first:pt-0 @xl:grid-cols-[minmax(0,1fr)_70px_100px_80px_90px_32px] @xl:border-0 @xl:pt-0"
              >
                <Input
                  aria-label={`Position ${i + 1}: Bezeichnung`}
                  aria-invalid={!!errors[`lines.${i}.name`]}
                  value={l.name}
                  placeholder="Bezeichnung"
                  className="col-span-full @xl:col-span-1"
                  onChange={(e) => setLine(i, { name: e.target.value })}
                />
                <Input
                  aria-label={`Position ${i + 1}: Menge`}
                  inputMode="decimal"
                  value={l.quantity}
                  onChange={(e) => setLine(i, { quantity: e.target.value })}
                />
                <Input
                  aria-label={`Position ${i + 1}: Einzelpreis`}
                  aria-invalid={!!errors[`lines.${i}.unit_price`]}
                  inputMode="decimal"
                  placeholder="Preis"
                  value={l.unit_price}
                  onChange={(e) => setLine(i, { unit_price: e.target.value })}
                />
                <Select aria-label={`Position ${i + 1}: Steuersatz`} value={l.tax_rate} onChange={(e) =>
                    setLine(i, { tax_rate: e.target.value, ...(isZero(e.target.value) ? {} : { tax_case: null, case_rate: null }) })
                  }>
                  {[...new Set([...RATES, l.tax_rate])].map((r) => (
                    <option key={r} value={r}>
                      {r} %
                    </option>
                  ))}
                </Select>
                <span className="self-center text-right tabular-nums">{formatMoney(lineAmount(l))}</span>
                <IconButton
                  label={`Position ${i + 1} entfernen`}
                  onClick={() => set("lines", f.lines.filter((_, j) => j !== i))}
                >
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
                {itemsEnabled && (
                  <div className="col-span-full">
                    <ItemPicker line={l} index={i} error={errors[`lines.${i}.item_id`]} onChange={(changes) => setLine(i, changes)} />
                  </div>
                )}
                {accountsEnabled && (
                  <div className="col-span-full">
                    <AccountPicker
                      account={l.account}
                      label={l.account_label}
                      source={l.account_source}
                      index={i}
                      error={errors[`lines.${i}.account`]}
                      onChange={(changes) => setLine(i, changes)}
                    />
                  </div>
                )}
                {isZero(l.tax_rate) && (
                  <div className="col-span-full">
                    <TaxCasePicker
                      value={{ tax_case: l.tax_case ?? null, case_rate: l.case_rate ?? null }}
                      index={i}
                      net={lineAmount(l)}
                      error={errors[`lines.${i}.tax_case`] ?? errors[`lines.${i}.case_rate`]}
                      onChange={(changes) => setLine(i, changes)}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
          {suggestion && f.lines.some((l) => isZero(l.tax_rate) && !l.tax_case && l.unit_price.trim()) && (
            <TaxCaseHint suggestion={suggestion} onAccept={() => acceptTaxCase(suggestion)} />
          )}
          <ErrorBox message={errors.lines} />
          <div className="mt-2">
            <Button type="button" variant="ghost" onClick={() => set("lines", [...f.lines, { ...EMPTY_LINE }])}>
              <Plus size={15} aria-hidden="true" /> Position
            </Button>
          </div>

          <table className="mt-3 w-full border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="py-1.5 font-semibold">SATZ</th>
                <th className="py-1.5 text-right font-semibold">NETTO</th>
                <th className="py-1.5 text-right font-semibold">STEUER GERECHNET</th>
                <th className="w-[140px] py-1.5 pl-3 text-right font-semibold">STEUER LAUT BELEG</th>
              </tr>
            </thead>
            <tbody>
              {taxes.map((t) => (
                <tr key={t.rate} className="border-t border-line-soft">
                  <td className="py-1.5">{t.rate} %</td>
                  <td className="py-1.5 text-right tabular-nums">{formatMoney(t.net)}</td>
                  <td className="py-1.5 text-right tabular-nums text-muted">{formatMoney(t.computed)}</td>
                  <td className="py-1.5 pl-3">
                    {t.rate > 0 && (
                      <Input
                        aria-label={`Umsatzsteuer ${t.rate} % laut Beleg`}
                        inputMode="decimal"
                        placeholder="wie gerechnet"
                        value={f.vat[String(t.rate)] ?? ""}
                        onChange={(e) => set("vat", { ...f.vat, [String(t.rate)]: e.target.value })}
                        className="text-right"
                      />
                    )}
                  </td>
                </tr>
              ))}
              <tr className="border-t border-line font-semibold">
                <td className="py-2">Summe</td>
                <td className="py-2 text-right tabular-nums">{formatMoney(net)}</td>
                <td className="py-2 text-right tabular-nums" colSpan={2}>
                  Steuer {formatMoney(vat)} · brutto {formatMoney(net + vat)}
                </td>
              </tr>
            </tbody>
          </table>
        </Card>
      </fieldset>
    </form>
  ) : (
    existing && (
      <BookedLines
        invoice={existing}
        accountsEditable={canWrite && existing.status !== "cancelled"}
        onAccount={(position, account) => void run(() => changeAccount.mutateAsync({ position, account }))}
        onTaxCases={(lines) => void run(() => changeTaxCases.mutateAsync(lines))}
      />
    )
  );

  const tabs: DetailTab[] = [
    { key: "details", label: "Angaben", render: () => details },
    { key: "lines", label: "Positionen", count: f.lines.filter((l) => l.name.trim() || l.unit_price.trim()).length, render: () => positions },
    {
      key: "payments",
      label: "Zahlungen",
      count: existing?.payments.length,
      hidden: !existing || draft,
      render: () =>
        existing && (
          <div className="flex flex-col gap-4">
            <TransferCard invoice={existing} open={transferOpen} onOpen={setTransferOpen} />
            <PaymentsCard invoice={existing} />
          </div>
        ),
    },
    // Tabs anderer Module, z. B. Lager (Platz „eingangsrechnungen.invoice“, id = Beleg)
    ...(existing ? moduleTabs : []),
    {
      key: "flow",
      label: "Belegfluss",
      hidden: !existing,
      render: () => existing && <FlowTab kind="eingangsrechnungen.invoice" id={existing.id} />,
    },
    {
      key: "history",
      label: "Verlauf",
      hidden: !existing || !canHistory,
      render: () => existing && <HistoryCard entityType={ENTITY} entityId={existing.id} />,
    },
  ];
  const [, selectTab] = useDetailTab(tabs);

  const supplier = existing?.supplier || f.party_label || f.supplier_name;
  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/eingangsrechnungen", label: "Eingangsrechnungen" }}
        number={existing?.number}
        title={existing ? `${KIND_LABEL[existing.kind]}${supplier ? ` von ${supplier}` : ""}` : "Beleg erfassen"}
        badges={
          existing && (
            <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
              <StatusBadge invoice={existing} />
              {existing.supplier_number && <span>Nr. {existing.supplier_number}</span>}
              {existing.source && <Badge tone="info">aus {SOURCE_LABEL[existing.source] ?? existing.source}</Badge>}
              {existing.booked_at && <span>gebucht am {formatDate(existing.booked_at)}</span>}
            </div>
          )
        }
        figures={figures}
        actions={actions}
        dirty={dirty || (canWrite && !existing)}
        saving={save.isPending || saveNotes.isPending}
        onSave={canWrite && existing?.status !== "cancelled" ? onSave : undefined}
        saveLabel={existing ? "Speichern" : "Entwurf anlegen"}
      />
      {existing && <FlowBar kind="eingangsrechnungen.invoice" id={existing.id} />}
      <Notices scope={NOTICES} />
      <ErrorBox message={message && !Object.keys(errors).some((k) => k !== "file") ? message : null} />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <FilesCard
          invoice={existing}
          pending={newFile}
          selected={selected}
          onSelect={setSelected}
          onAdd={(file) => void addFile(file)}
          canAdd={editable}
          error={errors.file}
        />
        <div className="min-w-0">
          <DetailTabs label="Bereiche des Belegs" tabs={tabs} />
        </div>
      </div>
    </div>
  );
}

/** Gebuchter Beleg: Angaben nur zum Lesen; die Fälligkeit bleibt änderbar (Zahlungsplanung). */
function BookedDetails({
  invoice,
  dueDateEditable,
  onDueDate,
}: {
  invoice: Invoice;
  dueDateEditable: boolean;
  onDueDate: (dueDate: string, reason: string | null) => Promise<void>;
}) {
  const rows: [string, ReactNode][] = [
    ["Lieferant", invoice.party_id ? <Link to={`/kunden/${invoice.party_id}`}>{invoice.supplier}</Link> : invoice.supplier],
    ["Rechnungsnummer", invoice.supplier_number ?? "–"],
    ...(invoice.source ? ([["Herkunft", SOURCE_LABEL[invoice.source] ?? invoice.source]] as [string, ReactNode][]) : []),
    ["Rechnungsdatum", formatDate(invoice.invoice_date)],
    [
      "Leistung",
      invoice.service_date_end
        ? `${formatDate(invoice.service_date)} – ${formatDate(invoice.service_date_end)}`
        : formatDate(invoice.service_date),
    ],
  ];
  if (invoice.kind === "invoice") {
    rows.push(["Fällig", <DueDate key="due" invoice={invoice} editable={dueDateEditable} onSave={onDueDate} />]);
    if (invoice.skonto_until)
      rows.push(["Skonto", `${toInput(invoice.skonto_percent)} % = ${formatMoney(invoice.skonto_amount)} bis ${formatDate(invoice.skonto_until)}`]);
    if (invoice.iban) rows.push(["IBAN", <IbanCheck key="iban" invoice={invoice} />]);
    if (invoice.payment_reference) rows.push(["Verwendungszweck", invoice.payment_reference]);
  }
  if (invoice.credit_for_number) rows.push(["Gutschrift zu", invoice.credit_for_number]);
  if (invoice.cancelled_at) rows.push(["Storniert", `${formatDate(invoice.cancelled_at)}: ${invoice.cancel_reason}`]);
  return (
    <Card>
      <dl className="m-0 grid grid-cols-[160px_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-muted">{k}</dt>
            <dd className="m-0">{v}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

/** Fälligkeit eines gebuchten Belegs anzeigen und ändern (mit optionalem Grund, im Verlauf). */
function DueDate({
  invoice,
  editable,
  onSave,
}: {
  invoice: Invoice;
  editable: boolean;
  onSave: (dueDate: string, reason: string | null) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(invoice.due_date ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSave(value, reason.trim() || null);
      setEditing(false);
      setReason("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.due_date ?? err.message);
    } finally {
      setBusy(false);
    }
  }

  if (!editing)
    return (
      <span className="inline-flex items-center gap-1.5">
        {formatDate(invoice.due_date)}
        {editable && (
          <IconButton
            label="Fälligkeit ändern"
            onClick={() => {
              setValue(invoice.due_date ?? "");
              setEditing(true);
            }}
          >
            <Pencil size={14} aria-hidden="true" />
          </IconButton>
        )}
      </span>
    );
  return (
    <form onSubmit={save} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Fällig am">
          {(id) => <Input id={id} type="date" required value={value} onChange={(e) => setValue(e.target.value)} />}
        </Field>
        <Field label="Grund (optional)">
          {(id) => <Input id={id} maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
      </div>
      <ErrorBox message={error} />
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={busy || !value}>
          Fälligkeit speichern
        </Button>
        <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

/** Positionen eines gebuchten Belegs; Konto und Steuerschuld bleiben änderbar (gehören zur Buchung). */
function BookedLines({
  invoice,
  accountsEditable,
  onAccount,
  onTaxCases,
}: {
  invoice: Invoice;
  accountsEditable: boolean;
  onAccount: (position: number, account: string) => void;
  onTaxCases: (lines: ({ position: number } & TaxCaseChange)[]) => void;
}) {
  const suggestion = invoice.tax_case_suggestion;
  return (
    <Card>
      <CardTitle title="Positionen" sub={invoice.prices_gross ? "Preise brutto" : "Preise netto"} />
      {suggestion && accountsEditable && (
        <TaxCaseHint
          suggestion={suggestion}
          onAccept={() =>
            onTaxCases(
              invoice.lines
                .filter((l) => isZero(l.tax_rate) && !l.tax_case)
                .map((l) => ({ position: l.position, tax_case: suggestion.tax_case, case_rate: suggestion.case_rate })),
            )
          }
        />
      )}
      <table className="mt-3 w-full border-collapse text-[13px]">
        <tbody>
          {invoice.lines.map((l) => [
            <tr key={l.position} className="border-t border-line-soft">
              <td className="py-1.5">
                {l.name}
                {(l.item_id || l.no_item) && (
                  <div className="text-[12px] text-muted">
                    {l.item_id ? <Link to={`/artikel/${l.item_id}`}>{l.item_label ?? "Artikel"}</Link> : "kein Artikel"}
                  </div>
                )}
                {invoice.accounts_enabled && (
                  <AccountPicker
                    account={l.account}
                    label={l.account_label}
                    source={l.account_source}
                    index={l.position - 1}
                    readOnly={!accountsEditable}
                    onChange={(c) => onAccount(l.position, c.account)}
                  />
                )}
              </td>
              <td className="py-1.5 text-right text-muted tabular-nums">
                {toInput(l.quantity)} × {formatMoney(l.unit_price)}
              </td>
              <td className="py-1.5 text-right text-muted">{toInput(l.tax_rate)} %</td>
              <td className="py-1.5 text-right whitespace-nowrap tabular-nums">{formatMoney(l.amount)}</td>
            </tr>,
            isZero(l.tax_rate) && (accountsEditable || l.tax_case) && (
              <tr key={`${l.position}-steuer`}>
                <td className="pb-2" colSpan={4}>
                  <TaxCasePicker
                    value={{ tax_case: l.tax_case, case_rate: l.case_rate }}
                    index={l.position - 1}
                    net={Number(l.amount)}
                    readOnly={!accountsEditable}
                    onChange={(c) => onTaxCases([{ position: l.position, ...c }])}
                  />
                </td>
              </tr>
            ),
          ])}
          {invoice.taxes.map((t) => (
            <tr key={t.tax_rate} className="border-t border-line-soft text-muted">
              <td className="py-1.5" colSpan={3}>
                Umsatzsteuer {toInput(t.tax_rate)} % auf {formatMoney(t.net)}
              </td>
              <td className="py-1.5 text-right tabular-nums">{formatMoney(t.vat)}</td>
            </tr>
          ))}
          <tr className="border-t border-line font-semibold">
            <td className="py-2" colSpan={3}>
              Brutto (netto {formatMoney(invoice.total_net)})
            </td>
            <td className="py-2 text-right tabular-nums">{formatMoney(invoice.total_gross)}</td>
          </tr>
        </tbody>
      </table>
    </Card>
  );
}
