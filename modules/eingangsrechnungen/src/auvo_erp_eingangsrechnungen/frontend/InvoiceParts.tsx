// Teile der Belegseite: Lieferant laut Beleg (anlegen, bearbeiten, eingeben), Prüfungen, Belegdateien mit Vorschau.
import { Download, FileUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  http,
  IconButton,
  Input,
  Link,
  saveBlob,
  useCan,
  useDialog,
  useQuery,
} from "@auvo/core";

import { BASE, type Invoice, type InvoiceFile, MATCH_LABEL, type SupplierData, useEiMutation } from "./api";
import { formatXml, previewFile } from "./preview";

/** Felder des Lieferantenformulars, leer als "" (Schlüssel wie `SupplierData`). */
type SupplierValues = { [K in keyof SupplierData]: string };

const SUPPLIER_FIELDS: { key: keyof SupplierData; label: string; wide?: boolean; inputMode?: "email" | "tel" }[] = [
  { key: "name", label: "Name (Firma)", wide: true },
  { key: "street", label: "Straße und Hausnummer", wide: true },
  { key: "postal_code", label: "PLZ" },
  { key: "city", label: "Ort" },
  { key: "country", label: "Land (ISO, z. B. DE)" },
  { key: "contact_name", label: "Ansprechpartner" },
  { key: "vat_id", label: "USt-IdNr." },
  { key: "tax_number", label: "Steuernummer" },
  { key: "iban", label: "IBAN" },
  { key: "bic", label: "BIC" },
  { key: "email", label: "E-Mail", inputMode: "email" },
  { key: "phone", label: "Telefon", inputMode: "tel" },
];

function supplierValues(d: Partial<SupplierData>): SupplierValues {
  const out = {} as SupplierValues;
  for (const { key } of SUPPLIER_FIELDS) out[key] = d[key] ?? "";
  if (!out.country) out.country = "DE";
  return out;
}

/**
 * Lieferant laut Beleg (vom Import erkannt): passenden Partner übernehmen, so anlegen oder
 * vorher bearbeiten. Hat der Import keinen Lieferanten erkannt, lässt er sich hier vollständig
 * eingeben und anlegen (seit 0.53).
 */
export function RecognizedSupplier({ invoice, onAssign }: { invoice: Invoice; onAssign: (id: string, label: string) => void }) {
  const canCreate = useCan("parties.write");
  const dialog = useDialog();
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const create = useEiMutation((force: boolean) =>
    http.post<Invoice>(`${BASE}/invoices/${invoice.id}/create-supplier`, { force }),
  );
  const d = invoice.supplier_data;
  const matches = invoice.supplier_matches;

  if (editing)
    return (
      <SupplierForm
        invoice={invoice}
        title={d ? "Lieferant bearbeiten und anlegen" : "Lieferant eingeben und anlegen"}
        initial={supplierValues(d ?? { name: invoice.supplier_name ?? "", iban: invoice.iban })}
        onCreated={onAssign}
        onCancel={() => setEditing(false)}
      />
    );

  if (!d) {
    if (!canCreate) return null;
    return (
      <Card>
        <CardTitle title="Lieferant nicht erkannt" sub="Der Import hat keine Lieferantendaten im Beleg gefunden." />
        <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px]">
          <Button type="button" variant="secondary" onClick={() => setEditing(true)}>
            <Plus size={16} aria-hidden="true" /> Lieferant eingeben und anlegen
          </Button>
          <span className="text-muted">oder unten einen vorhandenen Lieferanten wählen</span>
        </div>
      </Card>
    );
  }

  const address = [d.street, [d.postal_code, d.city].filter(Boolean).join(" "), d.country && d.country !== "DE" ? d.country : null]
    .filter(Boolean)
    .join(", ");
  const rows: [string, string | null][] = [
    ["Anschrift", address || null],
    ["USt-IdNr.", d.vat_id],
    ["Steuernummer", d.tax_number],
    ["IBAN", d.iban],
    ["E-Mail", d.email],
    ["Telefon", d.phone],
    ["Ansprechpartner", d.contact_name],
  ];

  async function doCreate() {
    setError(null);
    if (
      matches.length &&
      !(await dialog.confirm({
        title: "Trotzdem neu anlegen?",
        message: "Es gibt schon einen passenden Partner im Kundenstamm.",
        confirmLabel: "Neu anlegen",
      }))
    )
      return;
    try {
      const inv = await create.mutateAsync(matches.length > 0);
      if (inv.party_id) onAssign(inv.party_id, inv.supplier);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <Card>
      <CardTitle title="Lieferant laut Beleg" sub="Vom Import erkannt, noch nicht im Kundenstamm zugeordnet." />
      <div className="mt-3 flex flex-col gap-3">
        <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-[13px]">
          <dt className="text-muted">Name</dt>
          <dd className="m-0 font-semibold">{d.name}</dd>
          {rows
            .filter(([, v]) => v)
            .map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted">{label}</dt>
                <dd className="m-0">{value}</dd>
              </div>
            ))}
        </dl>
        {matches.length > 0 && (
          <div className="flex flex-col gap-2">
            <span className="text-[13px] text-muted">
              {matches.length === 1 ? "Passender Partner im Kundenstamm:" : "Mehrere passende Partner im Kundenstamm:"}
            </span>
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
              {matches.map((m) => (
                <li key={m.id} className="flex flex-wrap items-center gap-2">
                  <Link to={`/kunden/${m.id}`}>{m.display_name}</Link>
                  <span className="text-muted">
                    {m.number} · gleiche {MATCH_LABEL[m.by]}
                  </span>
                  <Button type="button" variant="secondary" onClick={() => onAssign(m.id, m.display_name)}>
                    Zuordnen
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {canCreate && (
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant={matches.length ? "ghost" : "secondary"} onClick={doCreate} disabled={create.isPending}>
              <Plus size={16} aria-hidden="true" /> Als Lieferant anlegen
            </Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(true)} disabled={create.isPending}>
              <Pencil size={15} aria-hidden="true" /> Bearbeiten und anlegen …
            </Button>
          </div>
        )}
        <ErrorBox message={error} />
      </div>
    </Card>
  );
}

/**
 * Formular „Lieferant anlegen“ auf der Belegseite. Kein eigenes <form>: die Karte steht im
 * Formular des Belegs, Enter legt deshalb hier von Hand an. Die erkannten Daten am Beleg
 * bleiben unverändert (Herkunft), angelegt wird mit den Angaben im Formular.
 */
function SupplierForm({
  invoice,
  title,
  initial,
  onCreated,
  onCancel,
}: {
  invoice: Invoice;
  title: string;
  initial: SupplierValues;
  onCreated: (id: string, label: string) => void;
  onCancel: () => void;
}) {
  const dialog = useDialog();
  const [v, setV] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const create = useEiMutation((body: { force: boolean; supplier: Record<string, string | null> }) =>
    http.post<Invoice>(`${BASE}/invoices/${invoice.id}/create-supplier`, body),
  );

  async function save() {
    setError(null);
    setFields({});
    if (!v.name.trim()) {
      setFields({ "supplier.name": "Bitte den Namen angeben" });
      return;
    }
    const supplier = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.trim() || null]));
    let force = false;
    for (;;) {
      try {
        const inv = await create.mutateAsync({ force, supplier });
        if (inv.party_id) onCreated(inv.party_id, inv.supplier);
        return;
      } catch (err) {
        if (!(err instanceof ApiError)) throw err;
        // passender Partner im Stamm: nachfragen, dann trotzdem anlegen
        if (err.status === 409 && !force && err.message.startsWith("Passender Partner")) {
          const ok = await dialog.confirm({ title: "Trotzdem neu anlegen?", message: err.message, confirmLabel: "Neu anlegen" });
          if (!ok) return;
          force = true;
          continue;
        }
        setError(err.message);
        setFields(err.fields);
        return;
      }
    }
  }

  return (
    <Card className="@container">
      <CardTitle title={title} sub="Wird als Lieferant im Kundenstamm angelegt und dem Beleg zugeordnet." />
      <div
        role="group"
        aria-label={title}
        className="mt-3 flex flex-col gap-3"
        onKeyDown={(e) => {
          if (e.key === "Enter" && e.target instanceof HTMLInputElement) {
            e.preventDefault();
            void save();
          }
        }}
      >
        <div className="grid grid-cols-1 items-start gap-3 @md:grid-cols-2">
          {SUPPLIER_FIELDS.map(({ key, label, wide, inputMode }) => (
            <Field key={key} label={label} error={fields[`supplier.${key}`]} className={wide ? "@md:col-span-2" : ""}>
              {(fid) => (
                <Input
                  id={fid}
                  value={v[key]}
                  inputMode={inputMode}
                  required={key === "name"}
                  onChange={(e) => setV((old) => ({ ...old, [key]: e.target.value }))}
                />
              )}
            </Field>
          ))}
        </div>
        <ErrorBox message={error} />
        <div className="flex flex-wrap gap-2">
          <Button type="button" onClick={() => void save()} disabled={create.isPending}>
            <Plus size={16} aria-hidden="true" /> Lieferant anlegen
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel} disabled={create.isPending}>
            Abbrechen
          </Button>
        </div>
      </div>
    </Card>
  );
}

/** Hinweise und Hindernisse vor dem Buchen (vom Server). */
export function Checks({ invoice }: { invoice: Invoice }) {
  if (!invoice.errors.length && !invoice.warnings.length) return null;
  return (
    <div role="status" className="flex flex-col gap-1 border border-line bg-head px-3.5 py-2.5 text-[13px]">
      {invoice.errors.map((e) => (
        <span key={e} className="text-warn-text">
          Vor dem Buchen: {e}
        </span>
      ))}
      {invoice.warnings.map((w) => (
        <span key={w} className="text-muted">
          Hinweis: {w}
        </span>
      ))}
    </div>
  );
}

const ACCEPT = "application/pdf,application/xml,text/xml,image/png,image/jpeg,.xml";

/** Belegdateien mit Vorschau (PDF und Bilder im Browser, XML als Text). */
export function FilesCard({
  invoice,
  pending,
  selected,
  onSelect,
  onAdd,
  canAdd,
  error,
}: {
  invoice: Invoice | null;
  pending: File | null;
  selected: string | null;
  onSelect: (id: string) => void;
  onAdd: (file: File) => void;
  canAdd: boolean;
  error?: string;
}) {
  const files = invoice?.files ?? [];
  const current = files.find((x) => x.id === selected) ?? previewFile(files);
  const [dragging, setDragging] = useState(false);
  const removeFile = useEiMutation((fid: string) => http.del<Invoice>(`${BASE}/invoices/${invoice?.id}/files/${fid}`));

  return (
    <Card className="flex flex-col lg:sticky lg:top-28 lg:h-[calc(100vh-8rem)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Beleg" sub="PDF, XRechnung (XML), PNG oder JPEG, höchstens 20 MB" />
        {canAdd && (
          <label className="inline-flex cursor-pointer items-center gap-2 border border-line px-3 py-1.5 text-[13px] hover:bg-card-hover">
            <FileUp size={16} aria-hidden="true" /> Datei wählen
            <input
              type="file"
              accept={ACCEPT}
              className="sr-only"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onAdd(file);
                e.target.value = "";
              }}
            />
          </label>
        )}
      </div>
      <ErrorBox message={error} />
      {files.length > 0 && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {files.map((x) => (
            <li key={x.id} className="flex items-center gap-2 border-t border-line-soft py-1.5 text-[13px]">
              <button
                type="button"
                aria-pressed={x.id === current?.id}
                onClick={() => onSelect(x.id)}
                className={`min-w-0 flex-1 truncate border-0 bg-transparent p-0 text-left ${
                  x.id === current?.id ? "font-semibold text-text" : "text-blue"
                }`}
              >
                {x.filename}
              </button>
              <span className="text-faint">{x.role === "original" ? "Original" : "Anlage"}</span>
              <IconButton label={`${x.filename} herunterladen`} onClick={() => download(invoice!.id, x)}>
                <Download size={15} aria-hidden="true" />
              </IconButton>
              {canAdd && (
                <IconButton label={`${x.filename} entfernen`} onClick={() => removeFile.mutate(x.id)}>
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              )}
            </li>
          ))}
        </ul>
      )}
      {pending && <p className="mt-3 mb-0 text-muted">{pending.name} wird mit dem Entwurf gespeichert.</p>}
      {current ? (
        <Preview invoiceId={invoice!.id} file={current} />
      ) : (
        canAdd &&
        !pending && (
          <div
            role="presentation"
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              const file = e.dataTransfer.files[0];
              if (file) onAdd(file);
            }}
            className={`mt-3 border border-dashed px-4 py-12 text-center text-muted lg:flex lg:flex-1 lg:items-center lg:justify-center ${
              dragging ? "border-accent bg-card-hover" : "border-line"
            }`}
          >
            Belegdatei hierher ziehen oder „Datei wählen“. Ohne Beleg keine Buchung.
          </div>
        )
      )}
    </Card>
  );
}

async function download(invoiceId: string, file: InvoiceFile) {
  saveBlob(await http.blob(`${BASE}/invoices/${invoiceId}/files/${file.id}`), file.filename);
}

// Vorschau: auf schmalen Bildschirmen 75 % der Höhe, ab lg füllt sie die Karte
const FRAME = "mt-3 h-[75vh] min-h-0 border border-line lg:h-auto lg:flex-1";

function Preview({ invoiceId, file }: { invoiceId: string; file: InvoiceFile }) {
  const blob = useQuery({
    queryKey: ["eingangsrechnungen", "file", file.id],
    queryFn: () => http.blob(`${BASE}/invoices/${invoiceId}/files/${file.id}`),
    staleTime: Number.POSITIVE_INFINITY,
  });
  const isXml = file.content_type.includes("xml");
  const url = useMemo(
    () => (blob.data && !isXml ? URL.createObjectURL(new Blob([blob.data], { type: file.content_type })) : null),
    [blob.data, file.content_type, isXml],
  );
  useEffect(() => () => (url ? URL.revokeObjectURL(url) : undefined), [url]);
  const text = useQuery({
    queryKey: ["eingangsrechnungen", "file-text", file.id],
    queryFn: () => blob.data!.text(),
    enabled: isXml && !!blob.data,
  });

  if (blob.isError) return <ErrorBox message={blob.error.message} />;
  if (!blob.data) return <p className="mt-3 mb-0 text-muted">Lädt …</p>;
  if (isXml)
    return (
      <pre className={`mb-0 overflow-auto bg-head p-3 text-[11.5px] ${FRAME}`}>
        {text.data === undefined ? "" : formatXml(text.data)}
      </pre>
    );
  if (file.content_type === "application/pdf")
    return <iframe title={`Vorschau ${file.filename}`} src={url ?? undefined} className={`w-full ${FRAME}`} />;
  return <img src={url ?? undefined} alt={`Beleg ${file.filename}`} className={`w-full object-contain ${FRAME}`} />;
}
