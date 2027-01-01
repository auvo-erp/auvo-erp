import { CheckCircle2, ClipboardList, Hammer, PlayCircle, Receipt, RotateCcw, Send, Trash2, XCircle } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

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
  ModuleSlot,
  orNull,
  PartyPicker,
  previewTotals,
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
  addressText,
  ITEM_SEARCH,
  type Order,
  openQuantity,
  type Rest,
  type OrderInput,
  setHookWarnings,
  type TextBlock,
  type TextKind,
  useAuftraegeMutation,
  useHookWarnings,
  useOrder,
  useOrderFiles,
  useParty,
  useQuotesOfParty,
  useSettings,
  useTexts,
} from "./api";
import { DeliveryCard, RestQuestion } from "./DeliveryCard";
import { DocumentsCard } from "./DocumentsCard";
import { ApprovalBadge } from "./ApprovalsCard";
import { FilesTab } from "./FilesTab";
import { SendCard } from "./SendCard";
import { ShippingCard } from "./ShippingCard";
import { StatusBadge } from "./StatusBadge";

const ENTITY = "auftraege.order";

type FormState = {
  party_id: string;
  party_name: string;
  contact_id: string;
  delivery_address: string;
  order_date: string;
  delivery_date: string;
  customer_reference: string;
  subject: string;
  intro: string;
  closing: string;
  discount: string;
  notes: string;
};

/** Hinweise anderer Module zur letzten Aktion, z. B. „Bestand jetzt −2“ vom Lager. */
function HookWarnings() {
  const warnings = useHookWarnings();
  // beim Verlassen der Seite verwerfen
  useEffect(() => () => setHookWarnings([]), []);
  if (warnings.length === 0) return null;
  return (
    <div role="status" className="flex items-start justify-between gap-3 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
      <ul className="m-0 list-none p-0">
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
      <Button variant="ghost" onClick={() => setHookWarnings([])}>
        OK
      </Button>
    </div>
  );
}

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function fromOrder(o: Order): FormState {
  return {
    party_id: o.party_id,
    party_name: o.party_name,
    contact_id: o.contact_id ?? "",
    delivery_address: o.delivery_address ?? "",
    order_date: o.order_date,
    delivery_date: o.delivery_date ?? "",
    customer_reference: o.customer_reference ?? "",
    subject: o.subject ?? "",
    intro: o.intro ?? "",
    closing: o.closing ?? "",
    discount: Number(o.discount_percent) ? toInput(o.discount_percent) : "",
    notes: o.notes ?? "",
  };
}

export function OrderForm() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const order = useOrder(id);
  const quoteId = params.get("angebot");
  if (!id && quoteId) return <FromQuote quoteId={quoteId} />;
  if (id && order.isLoading) return <p className="text-muted">Lädt …</p>;
  if (id && order.isError) return <ErrorBox message={order.error.message} />;
  // Formular erst mit geladenen Daten; key: anderer Auftrag = neues Formular
  return <OrderEditor key={id ?? "neu"} existing={id ? order.data : undefined} />;
}

/** Auftrag aus einem Angebot anlegen (Knopf „Auftrag anlegen“ im Angebot). */
function FromQuote({ quoteId }: { quoteId: string }) {
  const navigate = useNavigate();
  const [message, setMessage] = useState<string | null>(null);
  const create = useAuftraegeMutation(() => http.post<Order>(`/api/auftraege/orders/from-quote/${quoteId}`));

  async function run() {
    setMessage(null);
    try {
      const o = await create.mutateAsync(undefined);
      navigate(`/auftraege/${o.id}`, { replace: true });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Auftrag aus Angebot</h1>
      <Card className="flex flex-col gap-3">
        <p className="m-0">
          Kunde, Texte und Positionen werden mit den Preisen des Angebots übernommen; das Angebot gilt danach als
          angenommen. Der Auftrag beginnt als Entwurf.
        </p>
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button variant="primary" onClick={run} disabled={create.isPending}>
            Auftrag anlegen
          </Button>
          <Button variant="ghost" onClick={() => navigate(-1)}>
            Abbrechen
          </Button>
        </div>
      </Card>
    </div>
  );
}

/** Angebote des gewählten Kunden zur Übernahme (nur mit Leserecht für Angebote). */
function QuotesOfParty({ partyId }: { partyId: string }) {
  const navigate = useNavigate();
  const quotes = useQuotesOfParty(partyId, useCan("angebote.read"));
  const open = (quotes.data ?? []).filter((q) => !q.order_id);
  if (open.length === 0) return null;
  return (
    <Card className="flex flex-col gap-2">
      <CardTitle title="Aus Angebot übernehmen" sub="Freigegebene Angebote dieses Kunden ohne Auftrag." />
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {open.map((q) => (
          <li key={q.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-1.5">
            <span>
              <span className="font-mono text-[12.5px] text-muted">{q.number}</span> {q.subject ?? ""}
              <span className="text-[12.5px] text-muted">
                {" "}
                · {formatDate(q.quote_date)} · {formatMoney(q.total_gross)}
              </span>
            </span>
            <Button variant="ghost" onClick={() => navigate(`/auftraege/neu?angebot=${q.id}`)}>
              Übernehmen …
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function TextPicker({ texts, kind, onPick }: { texts: TextBlock[]; kind: TextKind; onPick: (text: string) => void }) {
  const options = texts.filter((t) => t.kind === kind);
  if (options.length === 0) return null;
  return (
    <Select
      aria-label="Textbaustein übernehmen"
      value=""
      onChange={(e) => {
        const t = options.find((x) => x.id === e.target.value);
        if (t) onPick(t.text);
      }}
    >
      <option value="">Textbaustein …</option>
      {options.map((t) => (
        <option key={t.id} value={t.id}>
          {t.name}
        </option>
      ))}
    </Select>
  );
}

/** Tab, in dem ein Feld steht (für Fehler der API). */
export function tabOfField(field: string): "lines" | "details" {
  return field.startsWith("lines") || field === "discount_percent" || field.startsWith("tax_") ? "lines" : "details";
}

function OrderEditor({ existing }: { existing: Order | undefined }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const [params] = useSearchParams();
  const canWrite = useCan("auftraege.write");
  // Modul Rechnungen (falls installiert): Auftrag abrechnen
  const canInvoice = useCan("rechnungen.write");
  const canHistory = useCan("audit.view");
  const editing = existing !== undefined;
  const status = existing?.status ?? "draft";
  const draft = status === "draft";
  // bis „Erledigt“ bzw. „Storniert“ änderbar
  const editable = draft || status === "confirmed" || status === "in_progress";
  const readOnly = !canWrite || !editable;
  const fields = useFieldDefinitions(ENTITY);
  const texts = useTexts().data ?? [];
  const settings = useSettings().data;
  // Tabs anderer Module (Platz „auftraege.order“, id = Auftrag)
  const files = useOrderFiles(existing?.id);
  const moduleTabs = useSlotTabs("auftraege.order", existing?.id ?? "");

  const [f, setF] = useState<FormState>(() =>
    existing
      ? fromOrder(existing)
      : {
          party_id: params.get("kunde") ?? "",
          party_name: "",
          contact_id: "",
          delivery_address: "",
          order_date: today(),
          delivery_date: "",
          customer_reference: "",
          subject: "",
          intro: "",
          closing: "",
          discount: "",
          notes: "",
        },
  );
  const [rows, setRows] = useState<LineRow[]>(() => existing?.lines.map(lineRowFromLine) ?? []);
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
  const [askRest, setAskRest] = useState(false);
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

  // Erledigt oder storniert: nur die Notizen sind noch änderbar
  const notesDirty = !!existing && f.notes !== (existing.notes ?? "");
  const dirty = canWrite && (editable ? touched : notesDirty);
  const { allowNext } = useUnsavedChanges(dirty);

  // Vorschau während der Eingabe, sonst die gespeicherten Werte der API
  const live = (editable && touched) || !existing;
  const smallBusiness = existing && !editable ? existing.small_business : (settings?.small_business ?? false);
  const taxCase = smallBusiness ? null : tax.value === undefined ? (party.data?.reverse_charge ? "reverse" : null) : tax.value;
  const preview = previewTotals(
    rows.map((r) => ({ kind: r.kind, quantity: r.quantity, price: r.price, discount: r.discount, tax: r.tax, service: untaxedMode(taxCase) === "supply" && r.service })),
    f.discount,
    smallBusiness,
    taxCase !== null,
  );

  const base = `/api/auftraege/orders/${existing?.id}`;
  const save = useAuftraegeMutation((body: OrderInput) =>
    editing ? http.patch<Order>(base, body) : http.post<Order>("/api/auftraege/orders", body),
  );
  const confirm = useAuftraegeMutation(() => http.post<Order>(`${base}/confirm`));
  const setStatus = useAuftraegeMutation((body: { status: string; rest?: Rest }) => http.post<Order>(`${base}/status`, body));
  const remove = useAuftraegeMutation(() => http.del(base));
  const saveNotes = useAuftraegeMutation((notes: string | null) => http.patch<Order>(base, { notes }));

  function payload(): OrderInput {
    return {
      party_id: f.party_id,
      contact_id: f.contact_id || null,
      delivery_address: orNull(f.delivery_address),
      order_date: f.order_date,
      delivery_date: f.delivery_date || null,
      customer_reference: orNull(f.customer_reference),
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

  async function submit(e?: FormEvent): Promise<Order | null> {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    if (!f.party_id) {
      setErrors({ party_id: "Bitte einen Kunden wählen" });
      selectTab("details");
      return null;
    }
    try {
      const o = await save.mutateAsync(payload());
      // Stand der API übernehmen (Artikelpreise mit Staffel, bereinigte Texte)
      setF(fromOrder(o));
      setRows(o.lines.map(lineRowFromLine));
      setTax({ value: o.tax_case, reason: o.tax_reason ?? "" });
      setCustomEdits({});
      setTouched(false);
      if (!editing) {
        allowNext();
        navigate(`/auftraege/${o.id}`, { replace: true });
      }
      return o;
    } catch (err) {
      fail(err);
      return null;
    }
  }

  /** Ungespeicherte Änderungen vor Belegen und Versand speichern. */
  async function saveFirst(): Promise<boolean> {
    if (!touched || readOnly) return true;
    return (await submit()) !== null;
  }

  async function run(fn: () => Promise<unknown>) {
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      fail(err);
    }
  }

  /** Speichern im Kopf: änderbarer Auftrag ganz, erledigter oder stornierter nur die Notizen. */
  function onSave() {
    if (editable) void submit();
    else
      void run(async () => {
        const o = await saveNotes.mutateAsync(orNull(f.notes));
        setF((s) => ({ ...s, notes: o.notes ?? "" }));
        setTouched(false);
      });
  }

  const doConfirm = () =>
    run(async () => {
      if (!(await saveFirst())) return;
      await confirm.mutateAsync(undefined);
    });
  const changeStatus = (value: string, rest?: Rest) =>
    run(async () => {
      if (value === "cancelled") {
        const ok = await dialog.confirm({
          title: "Auftrag stornieren?",
          message: "Er ist danach gesperrt; nur Notizen und Dateien bleiben änderbar.",
          confirmLabel: "Stornieren",
          danger: true,
        });
        if (!ok) return;
      }
      const saved = touched && !readOnly ? await submit() : existing;
      if (!saved) return;
      // nach einer Teillieferung erst klären, was mit dem Rest ist
      if (value === "done" && !rest && saved.delivery_state === "partial") {
        setAskRest(true);
        return;
      }
      setAskRest(false);
      await setStatus.mutateAsync({ status: value, rest });
    });
  const doDelete = () =>
    run(async () => {
      const ok = await dialog.confirm({ title: "Entwurf endgültig löschen?", confirmLabel: "Löschen", danger: true });
      if (!ok) return;
      await remove.mutateAsync(undefined);
      allowNext();
      navigate("/auftraege", { replace: true });
    });
  async function startSend() {
    if (!(await saveFirst())) return;
    setSending(true);
  }

  const busy = save.isPending || confirm.isPending || setStatus.isPending;
  const contacts = party.data?.contacts ?? [];
  const addresses = (party.data?.addresses ?? []).filter((a) => a.kind === "shipping" || a.kind === "billing");
  const invoiced = !!existing?.invoiced_at;
  const gross = existing && !live ? Number(existing.total_gross) : preview.gross;

  // ---------- Kopf ----------
  const figures: Figure[] = [{ label: taxCase ? "Netto" : "Brutto", value: formatMoney(gross) }];
  if (f.delivery_date) figures.push({ label: "Liefertermin", value: formatDate(f.delivery_date) });

  const actions = existing && (canWrite || canInvoice) && (
    <>
      {canInvoice && !draft && status !== "cancelled" && !invoiced && (
        <Button
          onClick={() => {
            allowNext();
            navigate(`/rechnungen/neu?auftrag=${existing.id}`);
          }}
          disabled={busy}
        >
          <Receipt size={15} aria-hidden="true" /> Rechnung anlegen …
        </Button>
      )}
      {canWrite && draft && (
        <>
          <Button variant="ghost" onClick={doDelete} disabled={busy}>
            <Trash2 size={15} aria-hidden="true" /> Löschen
          </Button>
          <Button onClick={doConfirm} disabled={busy}>
            <CheckCircle2 size={15} aria-hidden="true" /> Bestätigen
          </Button>
        </>
      )}
      {canWrite && editable && (
        <Button variant="primary" onClick={startSend} disabled={busy}>
          <Send size={15} aria-hidden="true" /> Bestätigung senden …
        </Button>
      )}
      {canWrite && status === "confirmed" && (
        <Button onClick={() => changeStatus("in_progress")} disabled={busy}>
          <Hammer size={15} aria-hidden="true" /> In Arbeit
        </Button>
      )}
      {canWrite && (status === "confirmed" || status === "in_progress") && (
        <Button onClick={() => changeStatus("done")} disabled={busy}>
          <ClipboardList size={15} aria-hidden="true" /> Erledigt
        </Button>
      )}
      {canWrite && status === "in_progress" && (
        <Button variant="ghost" onClick={() => changeStatus("confirmed")} disabled={busy}>
          <RotateCcw size={15} aria-hidden="true" /> Zurück auf „Bestätigt“
        </Button>
      )}
      {canWrite && status === "done" && !invoiced && (
        <Button variant="ghost" onClick={() => changeStatus("in_progress")} disabled={busy}>
          <PlayCircle size={15} aria-hidden="true" /> Wieder öffnen
        </Button>
      )}
      {canWrite && (status === "confirmed" || status === "in_progress") && !invoiced && !existing.partly_invoiced && (
        <Button variant="ghost" onClick={() => changeStatus("cancelled")} disabled={busy}>
          <XCircle size={15} aria-hidden="true" /> Stornieren
        </Button>
      )}
    </>
  );

  // ---------- Tab „Angaben“ ----------
  const details = (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      {existing && !editable && (
        <p className="m-0 border border-line bg-head px-3.5 py-2.5 text-muted">
          {status === "done" ? `Erledigt am ${formatDate(existing.done_at)}` : `Storniert am ${formatDate(existing.cancelled_at)}`}{" "}
          und gesperrt. Notizen und Dateien bleiben änderbar.
          {invoiced && ` Abgerechnet am ${formatDate(existing.invoiced_at)}.`}
        </p>
      )}
      {existing && !draft && editable && touched && (
        <p className="m-0 text-[12.5px] text-muted">Nach dem Speichern eine neue Bestätigung senden oder aufbewahren.</p>
      )}
      {!editing && f.party_id && rows.length === 0 && <QuotesOfParty partyId={f.party_id} />}
      <fieldset disabled={readOnly} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        <Card className="flex flex-col gap-4">
          <CardTitle title="Kunde und Angaben" />
          <div className="grid items-start gap-3 md:grid-cols-2">
            <PartyPicker
              label="Kunde"
              value={f.party_id ? { id: f.party_id, display_name: party.data?.display_name ?? f.party_name } : null}
              onChange={(p) => {
                setF((s) => ({ ...s, party_id: p?.id ?? "", party_name: p?.display_name ?? "", contact_id: "", delivery_address: "" }));
                setTax({ value: undefined, reason: "" });
                touch();
              }}
              hint={draft ? undefined : "nach der Bestätigung fest"}
              error={errors.party_id}
              disabled={readOnly || !draft}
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
          <div className="grid items-start gap-3 md:grid-cols-[180px_180px_1fr]">
            <Field label="Auftragsdatum" error={errors.order_date}>
              {(id) => <Input id={id} type="date" {...text("order_date")} />}
            </Field>
            <Field label="Liefertermin" error={errors.delivery_date}>
              {(id) => <Input id={id} type="date" {...text("delivery_date")} />}
            </Field>
            <Field label="Bestellnummer des Kunden" error={errors.customer_reference}>
              {(id) => <Input id={id} {...text("customer_reference")} maxLength={100} />}
            </Field>
          </div>
          <div className="grid items-start gap-3 md:grid-cols-2">
            <Field label="Betreff" error={errors.subject}>
              {(id) => <Input id={id} {...text("subject")} maxLength={200} />}
            </Field>
            <div className="grid items-start gap-3 md:grid-cols-[1fr_200px]">
              <Field
                label="Lieferanschrift"
                error={errors.delivery_address}
                hint={f.delivery_address ? undefined : "leer: Rechnungsadresse des Kunden"}
              >
                {(id) => <Textarea id={id} rows={3} {...text("delivery_address")} maxLength={1000} />}
              </Field>
              {!readOnly && addresses.length > 0 && (
                <div className="md:pt-6">
                  <Select
                    aria-label="Adresse des Kunden übernehmen"
                    value=""
                    onChange={(e) => {
                      const a = addresses.find((x) => x.id === e.target.value);
                      if (a) set("delivery_address", addressText(a));
                    }}
                  >
                    <option value="">Adresse übernehmen …</option>
                    {addresses.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.kind === "shipping" ? "Lieferadresse" : "Rechnungsadresse"}: {a.street}, {a.city}
                      </option>
                    ))}
                  </Select>
                </div>
              )}
            </div>
          </div>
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

      {/* Notizen bleiben auch bei erledigten Aufträgen änderbar (Speichern im Kopf) */}
      <Card className="flex flex-col gap-3">
        <Field label="Interne Notizen" error={errors.notes} hint="erscheinen nicht auf den Belegen">
          {(id) => <Textarea id={id} rows={2} {...text("notes")} disabled={!canWrite} />}
        </Field>
      </Card>
    </form>
  );

  // ---------- Tab „Positionen“ ----------
  const positions = (
    <div className="flex flex-col gap-4">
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
              readOnly={readOnly}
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
            <CardTitle title="Summen" sub={live && existing ? "Vorschau; verbindlich nach dem Speichern" : undefined} />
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
        </fieldset>
      </form>
      {/* Karten anderer Module, z. B. Lager (Platz „auftraege.order“, id = Auftrag) */}
      {existing && !draft && <ModuleSlot slot="auftraege.order" id={existing.id} />}
    </div>
  );

  const tabs: DetailTab[] = [
    { key: "details", label: "Angaben", render: () => details },
    {
      key: "lines",
      label: "Positionen",
      count: rows.filter((r) => r.kind === "item" || r.kind === "free").length,
      render: () => positions,
    },
    {
      key: "documents",
      label: "Belege",
      count: existing?.documents.length,
      hidden: !existing,
      render: () =>
        existing && (
          <div className="flex flex-col gap-4">
            {!draft && existing.delivery_state !== "legacy" && (
              // neu aufbauen, sobald sich der offene Rest ändert: Mengen wieder vorbelegt
              <DeliveryCard
                key={existing.lines.map((l) => `${l.id}:${openQuantity(l)}`).join()}
                order={existing}
                canCreate={canWrite && (status === "confirmed" || status === "in_progress")}
                unsaved={touched}
              />
            )}
            <DocumentsCard order={existing} canWrite={canWrite} editable={editable} beforeStore={saveFirst} />
            {existing.documents.some((d) => d.kind === "delivery_note") && (
              <ShippingCard order={existing} party={party.data} contactId={f.contact_id || null} canWrite={canWrite} />
            )}
          </div>
        ),
    },
    {
      key: "files",
      label: "Dateien",
      count: files.data?.length,
      hidden: !existing,
      render: () => existing && <FilesTab order={existing} party={party.data} canWrite={canWrite} />,
    },
    ...(existing && !draft ? moduleTabs : []),
    {
      key: "flow",
      label: "Belegfluss",
      hidden: !existing,
      render: () => existing && <FlowTab kind="auftraege.order" id={existing.id} />,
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
        back={{ to: "/auftraege", label: "Aufträge" }}
        number={existing?.number}
        title={existing ? `Auftrag von ${party.data?.display_name ?? existing.party_name}` : "Neuer Auftrag"}
        badges={
          existing && (
            <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
              <StatusBadge order={existing} />
              {existing.delivery_state === "partial" && status !== "cancelled" && !existing.rest && (
                <Badge tone="warn">Teilweise geliefert</Badge>
              )}
              {existing.approval && <ApprovalBadge status={existing.approval} />}
              {existing.rest && <Badge>{existing.rest === "dropped" ? "Rest entfällt" : "Rest ohne Lieferschein geliefert"}</Badge>}
              {existing.customer_reference && <Badge>Bestellung {existing.customer_reference}</Badge>}
              {existing.confirmed_at && <span>bestätigt am {formatDate(existing.confirmed_at)}</span>}
              {existing.quote_number && existing.quote_id && (
                <span>
                  aus Angebot{" "}
                  <Link to={`/angebote/${existing.quote_id}`} className="text-muted hover:text-accent">
                    {existing.quote_number}
                  </Link>
                </span>
              )}
            </div>
          )
        }
        figures={figures}
        actions={actions}
        dirty={dirty || (canWrite && !editing)}
        saving={save.isPending || saveNotes.isPending}
        onSave={canWrite ? onSave : undefined}
        saveLabel={editing ? "Speichern" : "Anlegen"}
      />
      {existing && <FlowBar kind="auftraege.order" id={existing.id} />}
      {sending && existing && (
        <SendCard order={existing} party={party.data} contactId={f.contact_id || null} onClose={() => setSending(false)} />
      )}
      {askRest && existing && (
        <RestQuestion order={existing} busy={busy} onChoose={(rest) => changeStatus("done", rest)} onClose={() => setAskRest(false)} />
      )}
      {existing?.rest === "dropped" && !invoiced && (
        <p role="status" className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          Der offene Rest entfällt, eine Rechnung übernimmt aber die vollen Mengen. Vorher den Auftrag wieder öffnen und die
          Mengen auf das Gelieferte kürzen.
        </p>
      )}
      <ErrorBox message={message} />
      <HookWarnings />
      <DetailTabs label="Bereiche des Auftrags" tabs={tabs} />
    </div>
  );
}
