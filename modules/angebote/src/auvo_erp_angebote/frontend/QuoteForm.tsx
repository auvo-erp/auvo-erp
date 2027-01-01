import { CheckCircle2, ClipboardCheck, Copy, FileDown, GitBranch, Lock, Send, Trash2, XCircle } from "lucide-react";
import { type FormEvent, useState } from "react";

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
  ITEM_SEARCH,
  type Quote,
  type QuoteInput,
  type TextBlock,
  type TextKind,
  useAngeboteMutation,
  useParty,
  useQuote,
  useSettings,
  useTexts,
} from "./api";
import { OnlineCard } from "./OnlineCard";
import { SendCard } from "./SendCard";
import { StatusBadge } from "./StatusBadge";

const ENTITY = "angebote.quote";

type FormState = {
  party_id: string;
  party_name: string;
  contact_id: string;
  quote_date: string;
  valid_until: string;
  subject: string;
  intro: string;
  closing: string;
  discount: string;
  notes: string;
};

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function fromQuote(q: Quote): FormState {
  return {
    party_id: q.party_id,
    party_name: q.party_name,
    contact_id: q.contact_id ?? "",
    quote_date: q.quote_date,
    valid_until: q.valid_until,
    subject: q.subject ?? "",
    intro: q.intro ?? "",
    closing: q.closing ?? "",
    discount: Number(q.discount_percent) ? toInput(q.discount_percent) : "",
    notes: q.notes ?? "",
  };
}

export function QuoteForm() {
  const { id } = useParams();
  const quote = useQuote(id);
  if (id && quote.isLoading) return <p className="text-muted">Lädt …</p>;
  if (id && quote.isError) return <ErrorBox message={quote.error.message} />;
  // Formular erst mit geladenen Daten; key: anderes Angebot = neues Formular
  return <QuoteEditor key={id ?? "neu"} existing={id ? quote.data : undefined} />;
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


function QuoteEditor({ existing }: { existing: Quote | undefined }) {
  const navigate = useNavigate();
  const dialog = useDialog();
  const [params] = useSearchParams();
  const canWrite = useCan("angebote.write");
  // Recht gibt es nur, wenn das Modul Aufträge installiert ist
  const canOrder = useCan("auftraege.write");
  const canHistory = useCan("audit.view");
  const editing = existing !== undefined;
  const draft = !existing || existing.status === "draft";
  const readOnly = !canWrite || !draft;
  const fields = useFieldDefinitions(ENTITY);
  const texts = useTexts().data ?? [];
  const settings = useSettings().data;

  const [f, setF] = useState<FormState>(() =>
    existing
      ? fromQuote(existing)
      : {
          party_id: params.get("kunde") ?? "",
          party_name: "",
          contact_id: "",
          quote_date: today(),
          valid_until: "",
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

  // Freigegeben: nur die Notizen sind noch änderbar
  const notesDirty = !!existing && f.notes !== (existing.notes ?? "");
  const dirty = canWrite && (draft ? touched : notesDirty);
  const { allowNext } = useUnsavedChanges(dirty);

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

  const base = `/api/angebote/quotes/${existing?.id}`;
  const save = useAngeboteMutation((body: QuoteInput) =>
    editing ? http.patch<Quote>(base, body) : http.post<Quote>("/api/angebote/quotes", body),
  );
  const action = useAngeboteMutation((path: string) => http.post<Quote>(`${base}/${path}`));
  const setStatus = useAngeboteMutation((status: string) => http.post<Quote>(`${base}/status`, { status }));
  const remove = useAngeboteMutation(() => http.del(base));
  const saveNotes = useAngeboteMutation((notes: string | null) => http.patch<Quote>(base, { notes }));

  function payload(): QuoteInput {
    return {
      party_id: f.party_id,
      contact_id: f.contact_id || null,
      quote_date: f.quote_date,
      ...(f.valid_until ? { valid_until: f.valid_until } : {}),
      subject: orNull(f.subject),
      intro: orNull(f.intro),
      closing: orNull(f.closing),
      discount_percent: fromInput(f.discount) ?? "0",
      // neu und Kunde noch nicht geladen: weglassen, dann setzt die API die Vorgabe des Kunden
      tax_case: tax.value === undefined && !existing && !party.data ? undefined : taxCase,
      tax_reason: taxCase === "exempt" ? orNull(tax.reason) : null,
      notes: orNull(f.notes),
      custom: customPayload(fields.data, customEdits, existing?.custom, !editing),
      lines: linesPayload(rows),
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

  async function submit(e?: FormEvent): Promise<Quote | null> {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    if (!f.party_id) {
      setErrors({ party_id: "Bitte einen Kunden wählen" });
      selectTab("details");
      return null;
    }
    try {
      const q = await save.mutateAsync(payload());
      // Stand der API übernehmen (Artikelpreise mit Staffel, bereinigte Texte)
      setF(fromQuote(q));
      setRows(q.lines.map(lineRowFromLine));
      setTax({ value: q.tax_case, reason: q.tax_reason ?? "" });
      setCustomEdits({});
      setTouched(false);
      if (!editing) {
        allowNext();
        navigate(`/angebote/${q.id}`, { replace: true });
      }
      return q;
    } catch (err) {
      fail(err);
      return null;
    }
  }

  /** Ungespeicherte Änderungen vor Vorschau, Freigabe und Versand speichern. */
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

  /** Speichern im Kopf: Entwurf ganz, freigegebenes Angebot nur die Notizen. */
  function onSave() {
    if (draft) void submit();
    else
      void run(async () => {
        const q = await saveNotes.mutateAsync(orNull(f.notes));
        setF((s) => ({ ...s, notes: q.notes ?? "" }));
        setTouched(false);
      });
  }

  const doFinalize = () =>
    run(async () => {
      const ok = await dialog.confirm({
        title: "Angebot freigeben?",
        message: "Es bekommt seine Nummer und ist danach gesperrt; Änderungen nur noch über „Neue Version“.",
        confirmLabel: "Freigeben",
      });
      if (!ok || !(await saveFirst())) return;
      await action.mutateAsync("finalize");
    });
  const doCopy = (path: "new-version" | "copy") =>
    run(async () => {
      const q = await action.mutateAsync(path);
      allowNext();
      navigate(`/angebote/${q.id}`);
    });
  const doStatus = (status: string) => run(() => setStatus.mutateAsync(status));
  const doDownload = () =>
    run(async () => {
      if (!(await saveFirst())) return;
      const blob = await http.blob(`${base}/pdf`);
      saveBlob(blob, existing?.number ? `Angebot_${existing.number}.pdf` : "Angebot_Entwurf.pdf");
    });
  const doDelete = () =>
    run(async () => {
      const ok = await dialog.confirm({ title: "Entwurf endgültig löschen?", confirmLabel: "Löschen", danger: true });
      if (!ok) return;
      await remove.mutateAsync(undefined);
      allowNext();
      navigate("/angebote", { replace: true });
    });
  async function startSend() {
    if (!(await saveFirst())) return;
    setSending(true);
  }

  const busy = save.isPending || action.isPending || setStatus.isPending;
  const contacts = party.data?.contacts ?? [];
  const status = existing?.status;
  const gross = existing && !live ? Number(existing.total_gross) : preview.gross;

  // ---------- Kopf ----------
  const figures: Figure[] = [{ label: taxCase ? "Netto" : "Brutto", value: formatMoney(gross) }];
  const validUntil = f.valid_until || existing?.valid_until;
  if (validUntil) figures.push({ label: "Gültig bis", value: formatDate(validUntil), tone: existing?.expired ? "warn" : undefined });

  const actions = existing && (
    <>
      <Button variant="ghost" onClick={doDownload} disabled={busy}>
        <FileDown size={15} aria-hidden="true" /> {draft ? "PDF-Vorschau" : "PDF"}
      </Button>
      {canWrite && draft && (
        <>
          <Button variant="ghost" onClick={doDelete} disabled={busy}>
            <Trash2 size={15} aria-hidden="true" /> Löschen
          </Button>
          <Button onClick={doFinalize} disabled={busy}>
            <Lock size={15} aria-hidden="true" /> Freigeben
          </Button>
        </>
      )}
      {canWrite && (status === "draft" || status === "open" || status === "accepted") && (
        <Button variant="primary" onClick={startSend} disabled={busy}>
          <Send size={15} aria-hidden="true" /> Senden …
        </Button>
      )}
      {canWrite && status === "open" && (
        <>
          <Button onClick={() => doStatus("accepted")} disabled={busy}>
            <CheckCircle2 size={15} aria-hidden="true" /> Angenommen
          </Button>
          <Button variant="ghost" onClick={() => doStatus("declined")} disabled={busy}>
            <XCircle size={15} aria-hidden="true" /> Abgelehnt
          </Button>
        </>
      )}
      {canWrite && (status === "accepted" || status === "declined") && (
        <Button variant="ghost" onClick={() => doStatus("open")} disabled={busy}>
          Entscheidung zurücknehmen
        </Button>
      )}
      {canWrite && (status === "open" || status === "declined") && !existing.replaced_by_id && (
        <Button variant="ghost" onClick={() => doCopy("new-version")} disabled={busy}>
          <GitBranch size={15} aria-hidden="true" /> Neue Version
        </Button>
      )}
      {canOrder && (status === "open" || status === "accepted") && (
        <Button
          onClick={() => {
            allowNext();
            navigate(`/auftraege/neu?angebot=${existing.id}`);
          }}
          disabled={busy}
        >
          <ClipboardCheck size={15} aria-hidden="true" /> Auftrag anlegen
        </Button>
      )}
      {canWrite && (
        <Button variant="ghost" onClick={() => doCopy("copy")} disabled={busy}>
          <Copy size={15} aria-hidden="true" /> Kopieren
        </Button>
      )}
    </>
  );

  // ---------- Tab „Angaben“ ----------
  const details = (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      {existing && !draft && (
        <p className="m-0 border border-line bg-head px-3.5 py-2.5 text-muted">
          Freigegeben am {formatDate(existing.finalized_at)} und gesperrt. Änderungen über „Neue Version“; das PDF
          bleibt unverändert gespeichert. Notizen bleiben änderbar.
          {existing.sent_at && ` Versendet am ${formatDate(existing.sent_at)}.`}
        </p>
      )}
      <fieldset disabled={readOnly} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        <Card className="flex flex-col gap-4">
          <CardTitle title="Kunde und Angaben" />
          <div className="grid items-start gap-3 md:grid-cols-2">
            <PartyPicker
              label="Kunde"
              value={f.party_id ? { id: f.party_id, display_name: party.data?.display_name ?? f.party_name } : null}
              onChange={(p) => {
                setF((s) => ({ ...s, party_id: p?.id ?? "", party_name: p?.display_name ?? "", contact_id: "" }));
                setTax({ value: undefined, reason: "" });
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
          <div className="grid items-start gap-3 md:grid-cols-[180px_180px_1fr]">
            <Field label="Angebotsdatum" error={errors.quote_date}>
              {(id) => <Input id={id} type="date" {...text("quote_date")} />}
            </Field>
            <Field
              label="Gültig bis"
              error={errors.valid_until}
              hint={f.valid_until ? undefined : `leer: ${settings?.validity_days ?? 30} Tage`}
            >
              {(id) => <Input id={id} type="date" {...text("valid_until")} />}
            </Field>
            <Field label="Betreff" error={errors.subject}>
              {(id) => <Input id={id} {...text("subject")} maxLength={200} />}
            </Field>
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

      {/* Notizen bleiben auch nach der Freigabe änderbar (Speichern im Kopf) */}
      <Card className="flex flex-col gap-3">
        <Field label="Interne Notizen" error={errors.notes} hint="erscheinen nicht im Angebot">
          {(id) => <Textarea id={id} rows={2} {...text("notes")} disabled={!canWrite} />}
        </Field>
      </Card>
    </form>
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
          customMade={party.data?.kind === "person"}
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
  );

  const moduleTabs = useSlotTabs("angebote.quote", existing?.id ?? "");
  const tabs: DetailTab[] = [
    { key: "details", label: "Angaben", render: () => details },
    {
      key: "lines",
      label: "Positionen",
      count: rows.filter((r) => r.kind === "item" || r.kind === "free").length,
      render: () => positions,
    },
    {
      key: "online",
      label: "Online",
      hidden: !existing || draft,
      render: () => existing && <OnlineCard quote={existing} canWrite={canWrite} />,
    },
    ...(existing ? moduleTabs : []),
    {
      key: "flow",
      label: "Belegfluss",
      hidden: !existing,
      render: () => existing && <FlowTab kind="angebote.quote" id={existing.id} />,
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
        back={{ to: "/angebote", label: "Angebote" }}
        number={existing?.number}
        title={existing ? `Angebot an ${party.data?.display_name ?? existing.party_name}` : "Neues Angebot"}
        badges={
          existing && (
            <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
              <StatusBadge quote={existing} />
              {existing.version > 1 && <Badge>Version {existing.version}</Badge>}
              {existing.replaces_id && (
                <Link to={`/angebote/${existing.replaces_id}`} className="text-muted hover:text-accent">
                  vorige Version
                </Link>
              )}
              {existing.replaced_by_id && (
                <Link to={`/angebote/${existing.replaced_by_id}`} className="text-muted hover:text-accent">
                  neue Version
                </Link>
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
      {existing && <FlowBar kind="angebote.quote" id={existing.id} />}
      {sending && existing && (
        <SendCard quote={existing} party={party.data} contactId={f.contact_id || null} onClose={() => setSending(false)} />
      )}
      <ErrorBox message={message} />
      <DetailTabs label="Bereiche des Angebots" tabs={tabs} />
    </div>
  );
}
