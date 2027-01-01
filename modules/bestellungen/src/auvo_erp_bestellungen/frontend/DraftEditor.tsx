import { FileText, Mail, Plus, ShoppingCart, Trash2, XCircle } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  DetailHeader,
  ErrorBox,
  Field,
  FlowBar,
  formatMoney,
  fromInput,
  http,
  IconButton,
  Input,
  Link,
  PartyPicker,
  saveBlob,
  Select,
  Textarea,
  toInput,
  UNITS,
  useCan,
  useDialog,
  useNavigate,
  useSearchParams,
  useUnsavedChanges,
} from "@auvo/core";

import { type Line, type Order, type OrderInput, orderUrl, useOrderMutation, useParty } from "./api";
import { ItemAdd, type Picked } from "./ItemAdd";
import { SendCard } from "./SendCard";
import { ShopCard } from "./ShopCard";
import { StatusBadge } from "./StatusBadge";

type Row = {
  key: string;
  item_id: string | null;
  item_number: string | null;
  name: string;
  supplier_number: string;
  quantity: string;
  unit: string;
  price: string;
  note: string;
  sales_order_id: string | null;
  sales_order_number: string | null;
};
let nextKey = 0;
const newKey = () => `b${++nextKey}`;

const rowOf = (l: Line): Row => ({
  key: newKey(),
  item_id: l.item_id,
  item_number: l.item_number,
  name: l.name,
  supplier_number: l.supplier_number ?? "",
  quantity: toInput(l.quantity),
  unit: l.unit,
  price: toInput(l.price_net),
  note: l.note ?? "",
  sales_order_id: l.sales_order_id,
  sales_order_number: l.sales_order_number,
});

const rowOfItem = ({ item, quantity }: Picked): Row => ({
  key: newKey(),
  item_id: item.id,
  item_number: item.number,
  name: item.name,
  supplier_number: item.supplier_number ?? "",
  quantity: toInput(quantity),
  unit: item.unit,
  price: toInput(item.price_net),
  note: "",
  sales_order_id: null,
  sales_order_number: null,
});

/** Gewählte Artikel anfügen; steht einer (ohne Auftrag) schon da, steigt seine Menge. */
export function addPicked(rows: Row[], picked: Picked[]): Row[] {
  const next = [...rows];
  for (const p of picked) {
    const i = next.findIndex((r) => r.item_id === p.item.id && !r.sales_order_id);
    if (i < 0) next.push(rowOfItem(p));
    else next[i] = { ...next[i], quantity: toInput(String(Number(fromInput(next[i].quantity) ?? 0) + Number(p.quantity))) };
  }
  return next;
}

export function DraftEditor({ existing }: { existing: Order | null }) {
  const canWrite = useCan("bestellungen.write");
  const navigate = useNavigate();
  const dialog = useDialog();
  const [params] = useSearchParams();
  const [partyId, setPartyId] = useState(existing?.party_id ?? params.get("lieferant"));
  const party = useParty(partyId).data;
  const [contactId, setContactId] = useState(existing?.contact_id ?? null);
  const [reference, setReference] = useState(existing?.supplier_reference ?? "");
  const [expected, setExpected] = useState(existing?.expected_date ?? "");
  const [showPrices, setShowPrices] = useState<boolean | undefined>(existing?.show_prices);
  const [message, setMessage] = useState(existing?.message ?? "");
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [rows, setRows] = useState<Row[]>(() => (existing?.lines ?? []).map(rowOf));
  const [touched, setTouched] = useState(false);
  const [panel, setPanel] = useState<"shop" | "mail" | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const dirty = canWrite && (touched || !existing);
  const { allowNext } = useUnsavedChanges(dirty);

  /** Eingabe übernehmen und als geändert merken. */
  function edit<T>(set: (v: T) => void) {
    return (v: T) => {
      set(v);
      setTouched(true);
      setPanel(null);
    };
  }
  const update = (key: string, values: Partial<Row>) => edit(setRows)(rows.map((r) => (r.key === key ? { ...r, ...values } : r)));

  const body = (): OrderInput => ({
    party_id: partyId ?? undefined,
    contact_id: contactId,
    supplier_reference: reference.trim() || null,
    expected_date: expected || null,
    show_prices: showPrices,
    message: message.trim() || null,
    notes: notes.trim() || null,
    lines: rows.map((r) => ({
      item_id: r.item_id,
      name: r.name.trim() || null,
      supplier_number: r.supplier_number.trim() || null,
      quantity: fromInput(r.quantity) ?? "",
      unit: r.unit,
      price_net: fromInput(r.price),
      note: r.note.trim() || null,
      sales_order_id: r.sales_order_id,
    })),
  });
  const save = useOrderMutation(() =>
    existing ? http.patch<Order>(orderUrl(existing.id), body()) : http.post<Order>("/api/bestellungen/orders", body()),
  );
  const remove = useOrderMutation(() => http.del(orderUrl(existing!.id)));
  const cancel = useOrderMutation((reason: string) => http.post<Order>(`${orderUrl(existing!.id)}/cancel`, { reason }));
  const busy = save.isPending || remove.isPending || cancel.isPending;

  async function doSave(): Promise<boolean> {
    setErrors({});
    try {
      const saved = await save.mutateAsync(undefined);
      setTouched(false);
      setRows(saved.lines.map(rowOf));
      setShowPrices(saved.show_prices);
      if (!existing) {
        allowNext();
        navigate(`/bestellungen/${saved.id}`, { replace: true });
      }
      return true;
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors({ ...err.fields, form: Object.keys(err.fields).length ? "Bitte die markierten Angaben prüfen." : err.message });
      return false;
    }
  }

  async function openPanel(next: "shop" | "mail") {
    if (dirty && !(await doSave())) return;
    setPanel(next);
  }

  async function doRemove() {
    if (existing?.number) {
      const reason = await dialog.prompt({ title: `Bestellung ${existing.number} stornieren?`, message: "Der Lieferant erfährt davon nichts; sag ihm selbst Bescheid.", label: "Grund (optional)", minLength: 0, confirmLabel: "Stornieren" });
      if (reason === null) return;
      allowNext();
      await cancel.mutateAsync(reason);
      return;
    }
    if (!(await dialog.confirm({ title: "Entwurf löschen?", confirmLabel: "Löschen", danger: true }))) return;
    allowNext();
    navigate("/bestellungen", { replace: true });
    await remove.mutateAsync(undefined);
  }

  const total = rows.reduce((sum, r) => sum + Number(fromInput(r.quantity) ?? 0) * Number(fromInput(r.price) ?? 0), 0);
  const mailFirst = existing?.usual_channel === "mail";
  const shopButton = (
    <Button key="shop" variant={mailFirst ? "secondary" : "primary"} disabled={busy} onClick={() => void openPanel("shop")}>
      <ShoppingCart size={15} aria-hidden="true" /> Im Webshop bestellen
    </Button>
  );
  const mailButton = (
    <Button key="mail" variant={mailFirst ? "primary" : "secondary"} disabled={busy} onClick={() => void openPanel("mail")}>
      <Mail size={15} aria-hidden="true" /> Per Mail bestellen
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={{ to: "/bestellungen", label: "Bestellungen" }}
        number={existing?.number}
        title={existing ? `Bestellung bei ${existing.party_name}` : "Neue Bestellung"}
        badges={existing && <StatusBadge order={existing} />}
        figures={[
          { label: "Positionen", value: String(rows.length) },
          { label: "Summe netto", value: formatMoney(total) },
        ]}
        dirty={dirty}
        saving={save.isPending}
        onSave={canWrite ? () => void doSave() : undefined}
        saveLabel={existing ? "Speichern" : "Entwurf anlegen"}
        actions={
          canWrite &&
          existing && (
            <Button variant="ghost" disabled={busy} onClick={() => void doRemove()}>
              {existing.number ? <XCircle size={15} aria-hidden="true" /> : <Trash2 size={15} aria-hidden="true" />}
              {existing.number ? "Stornieren" : "Löschen"}
            </Button>
          )
        }
      />
      {existing && <FlowBar kind="bestellungen.order" id={existing.id} />}
      {canWrite && existing && rows.length > 0 && !panel && (
        <div className="flex flex-wrap gap-2">
          {mailFirst ? [mailButton, shopButton] : [shopButton, mailButton]}
          <Button
            variant="ghost"
            disabled={busy || dirty}
            title={dirty ? "Erst speichern" : undefined}
            onClick={async () => saveBlob(await http.blob(`${orderUrl(existing.id)}/pdf`), "Bestellung_Vorschau.pdf")}
          >
            <FileText size={15} aria-hidden="true" /> PDF-Vorschau
          </Button>
        </div>
      )}
      {panel === "shop" && existing && <ShopCard order={existing} onClose={() => setPanel(null)} />}
      {panel === "mail" && existing && party && <SendCard order={existing} party={party} onClose={() => setPanel(null)} />}
      <ErrorBox message={errors.form} />

      <Card className="flex flex-col gap-4">
        <div className="grid items-start gap-4 md:grid-cols-2">
          <PartyPicker
            label="Lieferant"
            only="supplier"
            disabled={!canWrite || !!existing?.number}
            value={partyId ? { id: partyId, display_name: party?.display_name ?? existing?.party_name ?? "Lieferant" } : null}
            onChange={(p) => {
              edit(setPartyId)(p?.id ?? null);
              setContactId(null);
            }}
            error={errors.party_id}
          />
          <Field label="Liefertermin" hint="optional; danach gilt die Lieferung als überfällig" error={errors.expected_date}>
            {(id) => <Input id={id} type="date" value={expected} disabled={!canWrite} onChange={(e) => edit(setExpected)(e.target.value)} />}
          </Field>
        </div>
      </Card>

      <Card className="flex flex-col gap-3">
        <CardTitle title="Positionen" sub="Preise netto. Nummern des Lieferanten merkt sich das ERP beim Bestellen." />
        {rows.length === 0 && <p className="m-0 text-muted">Noch keine Position.</p>}
        {rows.map((r, i) => (
          <LineRow key={r.key} row={r} index={i} errors={errors} disabled={!canWrite} onChange={(v) => update(r.key, v)} onRemove={() => edit(setRows)(rows.filter((x) => x.key !== r.key))} />
        ))}
        {canWrite && (
          <>
            <ItemAdd partyId={partyId} onAdd={(picked) => edit(setRows)(addPicked(rows, picked))} />
            <div>
              <Button
                type="button"
                variant="ghost"
                onClick={() =>
                  edit(setRows)([
                    ...rows,
                    { key: newKey(), item_id: null, item_number: null, name: "", supplier_number: "", quantity: "1", unit: "C62", price: "", note: "", sales_order_id: null, sales_order_number: null },
                  ])
                }
              >
                <Plus size={15} aria-hidden="true" /> Freie Position
              </Button>
            </div>
          </>
        )}
      </Card>

      <Card className="flex flex-col gap-4">
        <CardTitle title="Für die Bestellung per Mail" />
        <div className="grid items-start gap-4 md:grid-cols-2">
          <Field label="Ansprechpartner" error={errors.contact_id}>
            {(id) => (
              <Select id={id} value={contactId ?? ""} disabled={!canWrite || !party?.contacts.length} onChange={(e) => edit(setContactId)(e.target.value || null)}>
                <option value="">keiner</option>
                {party?.contacts.map((c) => (
                  <option key={c.id} value={c.id}>
                    {[c.first_name, c.last_name].filter(Boolean).join(" ")}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Nummer beim Lieferanten" hint="z. B. Angebot oder Bestellnummer im Webshop" error={errors.supplier_reference}>
            {(id) => <Input id={id} value={reference} maxLength={60} disabled={!canWrite} onChange={(e) => edit(setReference)(e.target.value)} />}
          </Field>
        </div>
        <Field label="Hinweis an den Lieferanten" hint="steht auf der Bestellung" error={errors.message}>
          {(id) => <Textarea id={id} rows={2} value={message} disabled={!canWrite} onChange={(e) => edit(setMessage)(e.target.value)} />}
        </Field>
        {existing && <Checkbox label="Preise auf der Bestellung zeigen" checked={showPrices ?? true} disabled={!canWrite} onChange={(e) => edit(setShowPrices)(e.target.checked)} />}
        <Field label="Notizen" hint="nur intern" error={errors.notes}>
          {(id) => <Textarea id={id} rows={2} value={notes} disabled={!canWrite} onChange={(e) => edit(setNotes)(e.target.value)} />}
        </Field>
      </Card>
    </div>
  );
}

function LineRow({
  row,
  index,
  errors,
  disabled,
  onChange,
  onRemove,
}: {
  row: Row;
  index: number;
  errors: Record<string, string>;
  disabled: boolean;
  onChange: (values: Partial<Row>) => void;
  onRemove: () => void;
}) {
  const label = `Position ${index + 1}`;
  const error = (field: string) => errors[`lines.${index}.${field}`];
  return (
    <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          {row.item_id ? (
            <span className="flex flex-wrap items-center gap-2">
              <Link to={`/artikel/${row.item_id}`}>
                <span className="font-mono text-[12px] text-muted">{row.item_number}</span> {row.name}
              </Link>
              {row.sales_order_id && (
                <Link to={`/auftraege/${row.sales_order_id}`} className="no-underline">
                  <Badge tone="info">für {row.sales_order_number}</Badge>
                </Link>
              )}
            </span>
          ) : (
            <Input aria-label={`${label}: Bezeichnung`} placeholder="Bezeichnung" value={row.name} maxLength={400} disabled={disabled} onChange={(e) => onChange({ name: e.target.value })} />
          )}
          {(error("item_id") || error("name")) && <div className="text-[12px] text-warn-text">{error("item_id") ?? error("name")}</div>}
        </div>
        {!disabled && (
          <IconButton label={`${label} entfernen`} onClick={onRemove}>
            <Trash2 size={15} aria-hidden="true" />
          </IconButton>
        )}
      </div>
      <div className="grid grid-cols-2 items-start gap-2 sm:grid-cols-[1.4fr_90px_130px_110px_2fr]">
        <Input aria-label={`${label}: Nummer des Lieferanten`} placeholder="Art.-Nr. Lieferant" value={row.supplier_number} maxLength={60} disabled={disabled} onChange={(e) => onChange({ supplier_number: e.target.value })} />
        <div>
          <Input aria-label={`${label}: Menge`} inputMode="decimal" value={row.quantity} aria-invalid={error("quantity") ? true : undefined} disabled={disabled} onChange={(e) => onChange({ quantity: e.target.value })} />
          {error("quantity") && <div className="text-[12px] text-warn-text">{error("quantity")}</div>}
        </div>
        {row.item_id ? (
          <span className="self-center text-[13px] text-muted">{UNITS[row.unit] ?? row.unit}</span>
        ) : (
          <Select aria-label={`${label}: Einheit`} value={row.unit} disabled={disabled} onChange={(e) => onChange({ unit: e.target.value })}>
            {Object.entries(UNITS).map(([code, text]) => (
              <option key={code} value={code}>
                {text}
              </option>
            ))}
          </Select>
        )}
        <div>
          <Input aria-label={`${label}: Preis netto`} placeholder="Preis netto" inputMode="decimal" value={row.price} disabled={disabled} onChange={(e) => onChange({ price: e.target.value })} />
          {error("price_net") && <div className="text-[12px] text-warn-text">{error("price_net")}</div>}
        </div>
        <Input className="col-span-2 sm:col-span-1" aria-label={`${label}: Notiz`} placeholder="Notiz, steht auf der Bestellung" value={row.note} maxLength={500} disabled={disabled} onChange={(e) => onChange({ note: e.target.value })} />
      </div>
    </div>
  );
}
