import { type FormEvent, type ReactNode, useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  type CustomEdits,
  CustomFieldCards,
  customPayload,
  DetailHeader,
  type DetailTab,
  DetailTabs,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  HistoryCard,
  http,
  Input,
  ModuleSlot,
  orNull,
  Segmented,
  Select,
  Textarea,
  useCan,
  useDetailTab,
  useFieldDefinitions,
  useMe,
  useNavigate,
  useParams,
  useSearchParams,
  useSlotTabs,
  useUnsavedChanges,
} from "@auvo/core";

import {
  fromInput,
  GROUP_LABEL,
  type Item,
  type ItemInput,
  type ItemKind,
  KIND_LABEL,
  ACCOUNT_GROUPS,
  useAccounts,
  TAX_RATES,
  toInput,
  UNITS,
  useArtikelMutation,
  useCategories,
  useItem,
  useManufacturers,
  useSupplierItems,
} from "./api";
import { ImagesCard } from "./ImagesCard";
import { SuppliersCard } from "./SuppliersCard";
import { TiersCard } from "./TiersCard";
import { VariantsCard } from "./VariantsCard";

const ENTITY = "artikel.item";
/** Felder im Tab „Preise & Einkauf“ (für den Sprung zum ersten Fehler) */
const PRICE_FIELDS = new Set(["price_gross", "purchase_price_net", "ean", "purchase_account"]);

type FormState = {
  number: string;
  kind: ItemKind;
  name: string;
  description: string;
  unit: string;
  tax_rate: string;
  price_gross: string;
  purchase_price_net: string;
  purchase_account: string;
  is_raw_material: boolean;
  is_finished_product: boolean;
  can_order: boolean;
  can_produce: boolean;
  can_sell: boolean;
  can_process: boolean;
  category_id: string;
  ean: string;
  notes: string;
  manufacturer_id: string;
  msrp_gross: string;
  material: string;
  print_details: string;
};

const EMPTY: FormState = {
  number: "",
  kind: "product",
  name: "",
  description: "",
  unit: "C62",
  tax_rate: "19",
  price_gross: "",
  purchase_price_net: "",
  purchase_account: "",
  is_raw_material: false,
  is_finished_product: false,
  can_order: true,
  can_produce: false,
  can_sell: true,
  can_process: true,
  category_id: "",
  ean: "",
  notes: "",
  manufacturer_id: "",
  msrp_gross: "",
  material: "",
  print_details: "",
};

function fromItem(i: Item): FormState {
  return {
    number: i.number,
    kind: i.kind,
    name: i.name,
    description: i.description ?? "",
    unit: i.unit,
    tax_rate: String(Number(i.tax_rate)),
    price_gross: toInput(i.price_gross),
    purchase_price_net: toInput(i.purchase_price_net),
    purchase_account: i.purchase_account ?? "",
    is_raw_material: i.is_raw_material,
    is_finished_product: i.is_finished_product,
    can_order: i.can_order,
    can_produce: i.can_produce,
    can_sell: i.can_sell,
    can_process: i.can_process,
    category_id: i.category_id ?? "",
    ean: i.ean ?? "",
    notes: i.notes ?? "",
    manufacturer_id: i.manufacturer_id ?? "",
    msrp_gross: toInput(i.msrp_gross),
    material: i.material ?? "",
    print_details: i.print_details ?? "",
  };
}

export function ItemForm() {
  const { id } = useParams();
  const item = useItem(id);
  if (id && item.isLoading) return <p className="text-muted">Lädt …</p>;
  if (id && item.isError) return <ErrorBox message={item.error.message} />;
  // Formular erst mit geladenen Daten; key: anderer Artikel = neues Formular
  return <ItemEditor key={id ?? "neu"} existing={id ? item.data : undefined} />;
}

function ItemEditor({ existing }: { existing: Item | undefined }) {
  const navigate = useNavigate();
  const canWrite = useCan("artikel.write");
  const editing = existing !== undefined;
  const variant = existing?.parent_id != null;

  const fields = useFieldDefinitions(ENTITY);
  // Einkaufskonto nur mit dem Modul Buchhaltung
  const withAccounts = useMe().data?.modules.includes("buchhaltung") ?? false;
  const accounts = useAccounts(withAccounts).data ?? [];

  // „Neue Leistung“ aus den Dienstleistungen: gleich als Leistung
  const asService = useSearchParams()[0].get("art") === "service";
  const [f, setF] = useState<FormState>(() =>
    existing ? fromItem(existing) : asService ? { ...EMPTY, kind: "service", can_order: false, can_process: false } : EMPTY,
  );
  // zuletzt gespeicherter Stand: Vergleich für „Ungespeichert“
  const [base, setBase] = useState<FormState>(f);
  const categories = useCategories(f.kind).data ?? [];
  // auch archivierte, damit ein schon gewählter Hersteller sichtbar bleibt
  const manufacturers = (useManufacturers(true).data ?? []).filter((m) => !m.archived_at || m.id === f.manufacturer_id);
  const [customEdits, setCustomEdits] = useState<CustomEdits>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setF((s) => ({ ...s, [key]: value }));
  const text = (key: keyof FormState) => ({
    value: f[key] as string,
    onChange: (e: { target: { value: string } }) => set(key, e.target.value as never),
  });

  const save = useArtikelMutation((body: ItemInput) =>
    editing ? http.patch<Item>(`/api/artikel/items/${existing.id}`, body) : http.post<Item>("/api/artikel/items", body),
  );
  const archive = useArtikelMutation((archived: boolean) =>
    http.patch<Item>(`/api/artikel/items/${existing?.id}`, { archived }),
  );

  function payload(): ItemInput {
    const own: ItemInput = {
      number: orNull(f.number),
      price_gross: fromInput(f.price_gross) ?? "0",
      purchase_price_net: fromInput(f.purchase_price_net),
      ean: orNull(f.ean),
      notes: orNull(f.notes),
      custom: customPayload(fields.data, customEdits, existing?.custom, !editing),
    };
    if (variant) {
      // Preis nur senden, wenn geändert: sonst würde er als „von Hand“ markiert
      if (existing && fromInput(f.price_gross) === fromInput(toInput(existing.price_gross))) delete own.price_gross;
      return own;
    }
    if (editing && !own.number) delete own.number;
    return {
      ...own,
      kind: f.kind,
      name: f.name.trim(),
      description: orNull(f.description),
      unit: f.unit,
      tax_rate: Number(f.tax_rate),
      is_raw_material: f.is_raw_material,
      is_finished_product: f.is_finished_product,
      can_order: f.can_order,
      can_produce: f.can_produce,
      can_sell: f.can_sell,
      can_process: f.can_process,
      category_id: f.category_id || null,
      ...(withAccounts ? { purchase_account: f.purchase_account || null } : {}),
      // Herstellerangaben nur bei Produkten (bei Leistungen ausgeblendet, bleiben erhalten)
      ...(f.kind === "product"
        ? {
            manufacturer_id: f.manufacturer_id || null,
            msrp_gross: fromInput(f.msrp_gross),
            material: orNull(f.material),
            print_details: orNull(f.print_details),
          }
        : {}),
    };
  }

  const dirty = JSON.stringify(f) !== JSON.stringify(base) || Object.keys(customEdits).length > 0;
  const { allowNext } = useUnsavedChanges(dirty);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const item = await save.mutateAsync(payload());
      setCustomEdits({});
      // Formular auf den gespeicherten Stand (gerundete Preise, vergebene Nummer)
      setF(fromItem(item));
      setBase(fromItem(item));
      if (!editing) {
        allowNext();
        navigate(item.kind === "service" ? `/artikel/leistungen/${item.id}` : `/artikel/${item.id}`, { replace: true });
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fields);
        setMessage(err.message);
        // Tab mit dem ersten fehlerhaften Feld öffnen
        const first = Object.keys(err.fields)[0];
        if (first) selectTab(PRICE_FIELDS.has(first) ? "prices" : "overview");
      } else throw err;
    }
  }

  const readOnly = !canWrite;
  const suppliers = useSupplierItems(existing?.id ?? "", editing).data;
  const moduleTabs = useSlotTabs(ENTITY, existing?.id ?? "");
  const canHistory = useCan("audit.view");

  const stammdaten = (
    <Card className="flex flex-col gap-4">
      <CardTitle title="Stammdaten" sub={variant ? "Bezeichnung, Einheit und Steuersatz kommen vom Grundartikel." : undefined} />
      {!variant && (
        <Segmented<ItemKind>
          label="Art"
          value={f.kind}
          // Gruppen gibt es je Art: beim Wechsel die Gruppe leeren
          onChange={(v) => setF((s) => ({ ...s, kind: v, category_id: v === s.kind ? s.category_id : "" }))}
          options={(["product", "service"] as const).map((k) => ({ value: k, label: KIND_LABEL[k] }))}
        />
      )}
      <div className="grid items-start gap-3 sm:grid-cols-[180px_1fr]">
        <Field label="Artikelnummer" error={errors.number} hint={editing ? undefined : "leer: nächste freie Nummer"}>
          {(id) => <Input id={id} {...text("number")} maxLength={40} />}
        </Field>
        <Field label="Bezeichnung" error={errors.name}>
          {(id) => <Input id={id} {...text("name")} maxLength={200} required disabled={variant} />}
        </Field>
      </div>
      <Field label="Text für Belege" error={errors.description} hint="erscheint im Angebot und in der Rechnung">
        {(id) => <Textarea id={id} {...text("description")} rows={3} disabled={variant} />}
      </Field>
      <div className="grid items-start gap-3 sm:grid-cols-3">
        <Field label="Einheit" error={errors.unit}>
          {(id) => (
            <Select id={id} {...text("unit")} disabled={variant}>
              {Object.entries(UNITS).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Umsatzsteuer" error={errors.tax_rate}>
          {(id) => (
            <Select id={id} {...text("tax_rate")} disabled={variant}>
              {TAX_RATES.map((r) => (
                <option key={r} value={String(r)}>
                  {r} %
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={GROUP_LABEL[f.kind].one} error={errors.category_id}>
          {(id) => (
            <Select id={id} {...text("category_id")} disabled={variant}>
              <option value="">–</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Interne Notizen" error={errors.notes}>
        {(id) => <Textarea id={id} {...text("notes")} rows={2} />}
      </Field>
      <div className="grid gap-2 sm:grid-cols-2">
        <Checkbox label="Rohmaterial" checked={f.is_raw_material} disabled={variant} onChange={(e) => set("is_raw_material", e.target.checked)} />
        <Checkbox label="Endprodukt" checked={f.is_finished_product} disabled={variant} onChange={(e) => set("is_finished_product", e.target.checked)} />
        <Checkbox label="Bestellbar" checked={f.can_order} disabled={variant} onChange={(e) => set("can_order", e.target.checked)} />
        <Checkbox label="Produzierbar" checked={f.can_produce} disabled={variant} onChange={(e) => set("can_produce", e.target.checked)} />
        <Checkbox label="Verkaufbar" checked={f.can_sell} disabled={variant} onChange={(e) => set("can_sell", e.target.checked)} />
        <Checkbox label="Verarbeitbar (in Stücklisten)" checked={f.can_process} disabled={variant} onChange={(e) => set("can_process", e.target.checked)} />
      </div>
    </Card>
  );

  const hersteller = f.kind === "product" && (
    <Card className="flex flex-col gap-4">
      <CardTitle title="Hersteller und Material" sub={variant ? "Kommt vom Grundartikel." : undefined} />
      <div className="grid items-start gap-3 sm:grid-cols-[1fr_200px]">
        <Field label="Hersteller" error={errors.manufacturer_id} hint={variant ? undefined : "Liste unter Artikel → Hersteller"}>
          {(id) => (
            <Select id={id} {...text("manufacturer_id")} disabled={variant}>
              <option value="">–</option>
              {manufacturers.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                  {m.archived_at ? " (archiviert)" : ""}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="UVP brutto (€)" error={errors.msrp_gross} hint="Preisempfehlung des Herstellers">
          {(id) => <Input id={id} {...text("msrp_gross")} inputMode="decimal" disabled={variant} />}
        </Field>
      </div>
      <Field label="Materialeigenschaften" error={errors.material} hint="z. B. Material, Zusammensetzung, Pflege">
        {(id) => <Textarea id={id} {...text("material")} rows={3} maxLength={5000} disabled={variant} />}
      </Field>
      <Field label="Druckdetails" error={errors.print_details} hint="z. B. Druckverfahren, Druckfläche, Position">
        {(id) => <Textarea id={id} {...text("print_details")} rows={3} maxLength={5000} disabled={variant} />}
      </Field>
    </Card>
  );

  const preise = (
    <Card className="flex flex-col gap-4">
      <CardTitle title="Preis und Kennzeichnung" />
      <div className="grid items-start gap-3 sm:grid-cols-3">
        <Field
          label="Verkaufspreis brutto (€)"
          error={errors.price_gross}
          hint={variant ? (existing?.price_manual ? "von Hand gesetzt" : "aus Grundpreis und Aufpreisen") : "bis zu vier Nachkommastellen"}
        >
          {(id) => <Input id={id} {...text("price_gross")} inputMode="decimal" />}
        </Field>
        <Field
          label="Einkaufspreis netto (€)"
          error={errors.purchase_price_net}
          hint={existing?.purchase_price_date ? `Stand ${formatDate(existing.purchase_price_date)}` : undefined}
        >
          {(id) => <Input id={id} {...text("purchase_price_net")} inputMode="decimal" />}
        </Field>
        <Field label="EAN" error={errors.ean}>
          {(id) => <Input id={id} {...text("ean")} inputMode="numeric" maxLength={18} />}
        </Field>
      </div>
      {withAccounts && (
        <div className="grid items-start gap-3 sm:grid-cols-3">
          <Field
            label="Einkaufskonto"
            error={errors.purchase_account}
            hint={variant ? "wie der Grundartikel" : "Vorbelegung für Positionen von Eingangsrechnungen"}
            className="sm:col-span-2"
          >
            {(id) => (
              <Select id={id} {...text("purchase_account")} disabled={variant}>
                <option value="">Standard aus den Einstellungen</option>
                {ACCOUNT_GROUPS.map(([group, label]) => (
                  <optgroup key={group} label={label}>
                    {accounts
                      .filter((a) => a.group === group && (!a.hidden || a.number === f.purchase_account))
                      .map((a) => (
                        <option key={a.number} value={a.number}>
                          {a.number} {a.label}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </Select>
            )}
          </Field>
        </div>
      )}
    </Card>
  );

  // Felder des Hauptformulars stehen in zwei Tabs; gespeichert wird über den Kopf.
  // Enter in einem Feld speichert wie der Knopf im Kopf.
  const form = (content: ReactNode) => (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={readOnly} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
        {content}
      </fieldset>
    </form>
  );

  const tabs: DetailTab[] = [
    {
      key: "overview",
      label: "Übersicht",
      render: () =>
        form(
          <>
            {stammdaten}
            {hersteller}
            {fields.data && fields.data.length > 0 && (
              <CustomFieldCards
                definitions={fields.data}
                edits={customEdits}
                base={existing?.custom}
                creating={!editing}
                onEdit={(key, v) => setCustomEdits((s) => ({ ...s, [key]: v }))}
                errors={errors}
              />
            )}
          </>,
        ),
    },
    {
      key: "prices",
      label: "Preise & Einkauf",
      render: () => (
        <>
          {form(preise)}
          {editing && !variant && <TiersCard item={existing} readOnly={readOnly} />}
        </>
      ),
    },
    {
      key: "variants",
      label: "Varianten",
      count: existing?.variants.length,
      hidden: !editing || variant,
      render: () => existing && <VariantsCard item={existing} readOnly={readOnly} />,
    },
    {
      key: "suppliers",
      label: "Lieferanten",
      count: suppliers?.length,
      hidden: !editing,
      render: () => existing && <SuppliersCard item={existing} readOnly={readOnly} />,
    },
    {
      key: "images",
      label: "Bilder",
      count: existing?.images.length,
      hidden: !editing,
      render: () => existing && <ImagesCard item={existing} readOnly={readOnly} />,
    },
    // Tabs anderer Module, z. B. Lager (Platz „artikel.item“, id = Artikel)
    ...(editing ? moduleTabs : []),
    {
      key: "history",
      label: "Verlauf",
      hidden: !editing || !canHistory,
      render: () => existing && <HistoryCard entityType={ENTITY} entityId={existing.id} />,
    },
  ];
  const [, selectTab] = useDetailTab(tabs);

  return (
    <div className="flex flex-col gap-4">
      <DetailHeader
        back={
          variant && existing
            ? { to: `/artikel/${existing.parent_id}`, label: `Grundartikel ${existing.parent_number}` }
            : (existing?.kind ?? f.kind) === "service"
              ? { to: "/artikel/leistungen", label: "Dienstleistungen" }
              : { to: "/artikel", label: "Artikel" }
        }
        number={editing ? existing.number : undefined}
        title={editing ? `${existing.name}${existing.variant_label ? ` (${existing.variant_label})` : ""}` : "Neuer Artikel"}
        badges={
          editing && (
            <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
              <Badge>{variant ? "Variante" : KIND_LABEL[existing.kind]}</Badge>
              {existing.archived_at && <Badge tone="warn">{variant ? "Abgeschaltet" : "Archiviert"}</Badge>}
              {existing.ean && <span>EAN {existing.ean}</span>}
            </div>
          )
        }
        figures={editing ? [{ label: "VK brutto", value: formatMoney(existing.price_gross) }] : []}
        extraFigures={editing && <ModuleSlot slot="artikel.figures" id={existing.id} fallback={null} />}
        actions={
          editing &&
          canWrite && (
            <Button
              variant={existing.archived_at ? "secondary" : "ghost"}
              disabled={archive.isPending}
              onClick={() => archive.mutate(!existing.archived_at)}
            >
              {existing.archived_at ? "Wiederherstellen" : variant ? "Variante abschalten" : "Archivieren"}
            </Button>
          )
        }
        dirty={canWrite && (dirty || !editing)}
        saving={save.isPending}
        onSave={canWrite ? () => void submit() : undefined}
        saveLabel={editing ? "Speichern" : "Anlegen"}
      />
      <ErrorBox message={message} />
      <DetailTabs label="Bereiche des Artikels" tabs={tabs} />
    </div>
  );
}
