import { Camera, Check, FileText, FileUp, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Input,
  Link,
  Notices,
  orNull,
  Segmented,
  Select,
  useDialog,
  useQuery,
  useUnsavedChanges,
} from "@auvo/core";

import { BASE, NOTICES, PAID_WITH_LABEL, type PaidWith, today, useEiMutation } from "./api";
import { preparePhoto } from "./photo";
import {
  amountOf,
  type ReceiptDraft,
  sumOf,
  useBookReceipts,
  useDuplicates,
  useReceiptDrafts,
  useReceiptOptions,
  useSaveReceipt,
} from "./receiptsApi";

const RATES = ["19", "7", "0"];
const PAID_WITH = (Object.keys(PAID_WITH_LABEL) as PaidWith[]).map((value) => ({ value, label: PAID_WITH_LABEL[value] }));

type Form = {
  supplier: string;
  day: string;
  category: string;
  paid_with: PaidWith;
  amounts: { tax_rate: string; gross: string }[];
  notes: string;
};

const emptyForm = (paid_with: PaidWith = "cash"): Form => ({
  supplier: "",
  day: today(),
  category: "",
  paid_with,
  amounts: [{ tax_rate: "19", gross: "" }],
  notes: "",
});

/** Kleinbelege: Kassenbon fotografieren und erfassen, darunter die Entwürfe prüfen und buchen. */
export function ReceiptsPage() {
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Kleinbelege</h1>
        <p className="mt-1 mb-0 text-muted">
          Kassenbon fotografieren und als Entwurf speichern, später prüfen und buchen.{" "}
          <Link to="/eingangsrechnungen?status=receipt" className="text-blue">
            Alle Kleinbelege
          </Link>
        </p>
      </div>
      <Notices scope={NOTICES} />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <CaptureCard />
        <DraftsCard />
      </div>
    </div>
  );
}

function CaptureCard() {
  const options = useReceiptOptions();
  const save = useSaveReceipt();
  const [f, setF] = useState<Form>(emptyForm);
  const [file, setFile] = useState<File | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const photo = useObjectUrl(file);

  const gross = sumOf(f.amounts.map((a) => a.gross));
  const supplier = useDebounced(f.supplier.trim());
  const duplicates = useDuplicates(supplier, f.day, useDebounced(gross));
  const dirty = !!file || !!f.supplier || !!f.notes || f.amounts.some((a) => a.gross);
  useUnsavedChanges(dirty);

  function set<K extends keyof Form>(key: K, value: Form[K]) {
    setF((old) => ({ ...old, [key]: value }));
    setDone(null);
  }

  /** Bekannter Händler: zuletzt genutzte Kategorie vorschlagen, eine Auswahl bleibt. */
  function setSupplier(name: string) {
    const known = options.data?.suppliers.find((s) => s.name.toLowerCase() === name.trim().toLowerCase());
    setF((old) => ({ ...old, supplier: name, category: old.category || known?.category || "" }));
    setDone(null);
  }

  function setAmount(i: number, changes: Partial<Form["amounts"][number]>) {
    set(
      "amounts",
      f.amounts.map((a, j) => (j === i ? { ...a, ...changes } : a)),
    );
  }

  async function choose(chosen: File | undefined) {
    if (!chosen) return;
    setDone(null);
    setErrors({});
    setMessage(null);
    setPreparing(true);
    try {
      setFile(await preparePhoto(chosen));
    } catch (err) {
      setErrors({ file: err instanceof Error ? err.message : "Das Foto lässt sich nicht lesen." });
    } finally {
      setPreparing(false);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    const found: Record<string, string> = {};
    if (!file) found.file = "Foto oder Datei fehlt";
    if (!f.supplier.trim()) found.supplier = "Händler fehlt";
    if (!f.day) found.day = "Datum fehlt";
    if (!f.category) found.category = "Bitte auswählen";
    f.amounts.forEach((a, i) => {
      if (!amountOf(a.gross)) found[`amounts.${i}.gross`] = "Betrag angeben, z. B. 12,50";
    });
    setErrors(found);
    if (Object.keys(found).length || !file) return;
    try {
      const saved = await save.mutateAsync({
        file,
        data: {
          supplier: f.supplier.trim(),
          day: f.day,
          category: f.category,
          paid_with: f.paid_with,
          amounts: f.amounts.map((a) => ({ tax_rate: a.tax_rate, gross: amountOf(a.gross) ?? "" })),
          notes: orNull(f.notes),
        },
      });
      setDone(`Gespeichert: ${saved.supplier}, ${formatMoney(saved.total_gross)}. Der nächste Beleg kann kommen.`);
      setF(emptyForm(f.paid_with));
      setFile(null);
      top.current?.scrollIntoView?.({ block: "nearest" });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  const pick = (label: string, icon: React.ReactNode, capture: boolean) => (
    <label className="inline-flex flex-1 cursor-pointer items-center justify-center gap-2 border border-info-line bg-info-bg px-3 py-3 font-semibold text-blue hover:bg-info-hover has-focus-visible:outline-2 has-focus-visible:outline-accent">
      {icon} {label}
      <input
        type="file"
        accept={capture ? "image/*" : "image/jpeg,image/png,application/pdf"}
        capture={capture ? "environment" : undefined}
        className="sr-only"
        onChange={(e) => {
          void choose(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </label>
  );

  return (
    <Card>
      <div ref={top} className="scroll-mt-20">
        <CardTitle title="Neuer Kleinbeleg" sub="Papierbeleg danach trotzdem aufheben." />
      </div>
      <div aria-live="polite" className="empty:hidden">
        {done && <p className="mt-3 mb-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">{done}</p>}
      </div>
      <form onSubmit={submit} noValidate aria-label="Neuer Kleinbeleg" className="mt-3 flex flex-col gap-3.5">
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            {pick(file ? "Neues Foto" : "Foto aufnehmen", <Camera size={18} aria-hidden="true" />, true)}
            {pick("Datei wählen", <FileUp size={18} aria-hidden="true" />, false)}
          </div>
          {preparing && <p className="m-0 text-muted">Foto wird vorbereitet …</p>}
          {file &&
            (file.type === "application/pdf" ? (
              <p className="m-0 flex items-center gap-2 text-muted">
                <FileText size={16} aria-hidden="true" /> {file.name}
              </p>
            ) : (
              photo && <img src={photo} alt="Vorschau des Belegs" className="max-h-[45vh] w-full border border-line object-contain" />
            ))}
          <ErrorBox message={errors.file} />
        </div>

        <Field label="Händler" error={errors.supplier}>
          {(id) => (
            <>
              <Input
                id={id}
                list={`${id}-known`}
                autoComplete="off"
                maxLength={200}
                value={f.supplier}
                onChange={(e) => setSupplier(e.target.value)}
              />
              <datalist id={`${id}-known`}>
                {options.data?.suppliers.map((s) => (
                  <option key={s.name} value={s.name} />
                ))}
              </datalist>
            </>
          )}
        </Field>

        {f.amounts.map((a, i) => (
          <div key={i} className="flex flex-wrap items-start gap-x-3 gap-y-2">
            <Field
              label={i === 0 ? "Betrag brutto" : `Betrag brutto (${i + 1}. Satz)`}
              error={errors[`amounts.${i}.gross`]}
              className="min-w-[120px] flex-1"
            >
              {(id) => (
                <Input
                  id={id}
                  inputMode="decimal"
                  placeholder="0,00"
                  value={a.gross}
                  onChange={(e) => setAmount(i, { gross: e.target.value })}
                />
              )}
            </Field>
            <Field label="Steuersatz" className="w-[100px]">
              {(id) => (
                <Select id={id} value={a.tax_rate} onChange={(e) => setAmount(i, { tax_rate: e.target.value })}>
                  {RATES.filter((r) => r === a.tax_rate || !f.amounts.some((x) => x.tax_rate === r)).map((r) => (
                    <option key={r} value={r}>
                      {r} %
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {i > 0 && (
              <div className="self-center pt-5">
                <IconButton
                  label={`${i + 1}. Steuersatz entfernen`}
                  onClick={() =>
                    set(
                      "amounts",
                      f.amounts.filter((_, j) => j !== i),
                    )
                  }
                >
                  <Trash2 size={16} aria-hidden="true" />
                </IconButton>
              </div>
            )}
          </div>
        ))}
        <div className="flex flex-wrap items-center justify-between gap-2">
          {f.amounts.length < RATES.length && (
            <Button
              variant="ghost"
              onClick={() =>
                set("amounts", [
                  ...f.amounts,
                  { tax_rate: RATES.find((r) => !f.amounts.some((a) => a.tax_rate === r)) ?? "0", gross: "" },
                ])
              }
            >
              <Plus size={15} aria-hidden="true" /> Weiterer Steuersatz
            </Button>
          )}
          {f.amounts.length > 1 && <span className="font-semibold tabular-nums">Zusammen {formatMoney(gross)}</span>}
        </div>
        <ErrorBox message={errors.amounts} />

        <Field label="Wofür" error={errors.category}>
          {(id) => (
            <Select id={id} value={f.category} onChange={(e) => set("category", e.target.value)}>
              <option value="">Bitte wählen …</option>
              {options.data?.categories.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Datum" error={errors.day}>
          {(id) => <Input id={id} type="date" max={today()} value={f.day} onChange={(e) => set("day", e.target.value)} />}
        </Field>
        <div className="flex flex-col items-start gap-1.5">
          <span className="text-[12.5px] font-semibold text-muted">Bezahlt mit</span>
          <Segmented label="Bezahlt mit" value={f.paid_with} options={PAID_WITH} onChange={(v) => set("paid_with", v)} />
          <span className="text-[12px] text-faint">
            {f.paid_with === "cash"
              ? "Gilt mit dem Buchen als bezahlt."
              : "Bleibt offen, bis die Zahlung im Kontoauszug zugeordnet ist."}
          </span>
        </div>
        <Field label="Notiz" hint="freiwillig, z. B. wofür genau">
          {(id) => <Input id={id} value={f.notes} onChange={(e) => set("notes", e.target.value)} />}
        </Field>

        {!!duplicates.data?.length && (
          <p role="status" className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
            Gleicher Händler, Tag und Betrag gibt es schon:{" "}
            <Link to={`/eingangsrechnungen/${duplicates.data[0].id}`} className="font-semibold text-warn-text underline">
              {duplicates.data[0].number ?? "Entwurf ansehen"}
            </Link>
            . Nur speichern, wenn es wirklich ein zweiter Beleg ist.
          </p>
        )}
        <ErrorBox message={options.error?.message} />
        {!errors.file && <ErrorBox message={message} />}
        <Button type="submit" variant="primary" className="py-3" disabled={save.isPending || preparing}>
          {save.isPending ? "Speichert …" : "Speichern"}
        </Button>
      </form>
    </Card>
  );
}

function DraftsCard() {
  const drafts = useReceiptDrafts();
  const book = useBookReceipts();
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());
  const list = drafts.data ?? [];
  const ids = list.filter((d) => checked.has(d.id) && d.errors.length === 0).map((d) => d.id);
  const total = sumOf(list.filter((d) => ids.includes(d.id)).map((d) => d.total_gross));

  function toggle(id: string, on: boolean) {
    setChecked((old) => {
      const next = new Set(old);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  return (
    <Card>
      <CardTitle
        title={list.length ? `Zu prüfen (${list.length})` : "Zu prüfen"}
        sub="Mit dem Foto vergleichen und anhaken. Gebuchte Belege lassen sich nicht mehr ändern."
      />
      <div aria-live="polite" className="flex flex-col gap-2 empty:hidden">
        <ErrorBox message={drafts.error?.message ?? book.error?.message} />
        {!!book.data?.booked && (
          <p className="mt-3 mb-0 text-good-text">
            {book.data.booked === 1 ? "1 Beleg gebucht." : `${book.data.booked} Belege gebucht.`}
          </p>
        )}
        {book.data?.failed.map((x) => (
          <ErrorBox key={x.id} message={`${x.supplier || "Beleg"} nicht gebucht: ${x.message}`} />
        ))}
      </div>
      {drafts.isLoading && <p className="mt-3 mb-0 text-muted">Lädt …</p>}
      {drafts.data && list.length === 0 && <p className="mt-3 mb-0 text-muted">Nichts zu prüfen.</p>}
      <ul className="mt-3 mb-0 flex list-none flex-col p-0">
        {list.map((d) => (
          <DraftRow key={d.id} draft={d} checked={checked.has(d.id)} onCheck={(on) => toggle(d.id, on)} />
        ))}
      </ul>
      {list.length > 0 && (
        <Button
          variant="primary"
          className="mt-3 w-full py-3"
          disabled={ids.length === 0 || book.isPending}
          onClick={() => book.mutate(ids, { onSuccess: () => setChecked(new Set()) })}
        >
          <Check size={16} aria-hidden="true" />
          {ids.length ? `Geprüfte buchen (${ids.length}, ${formatMoney(total)})` : "Geprüfte buchen"}
        </Button>
      )}
    </Card>
  );
}

function DraftRow({ draft: d, checked, onCheck }: { draft: ReceiptDraft; checked: boolean; onCheck: (on: boolean) => void }) {
  const dialog = useDialog();
  const [large, setLarge] = useState(false);
  const change = useEiMutation((paid_with: PaidWith) => http.patch(`${BASE}/invoices/${d.id}`, { paid_with }));
  const remove = useEiMutation(() => http.del(`${BASE}/invoices/${d.id}`));
  const isImage = !!d.file?.content_type.startsWith("image/");
  const blob = useQuery({
    queryKey: ["eingangsrechnungen", "file", d.file?.id],
    queryFn: () => http.blob(`${BASE}/invoices/${d.id}/files/${d.file?.id}`),
    enabled: isImage,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const typed = useMemo(
    () => (blob.data && d.file ? new Blob([blob.data], { type: d.file.content_type }) : null),
    [blob.data, d.file],
  );
  const url = useObjectUrl(typed);
  const account = d.lines[0]?.account;

  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3">
      <div className="flex items-start gap-3">
        {isImage ? (
          <button
            type="button"
            aria-expanded={large}
            aria-label={`Foto ${d.supplier} ${large ? "verkleinern" : "vergrößern"}`}
            onClick={() => setLarge(!large)}
            className="h-[84px] w-[64px] shrink-0 border border-line bg-head p-0"
          >
            {url && <img src={url} alt="" className="size-full object-cover" />}
          </button>
        ) : (
          <span className="flex h-[84px] w-[64px] shrink-0 items-center justify-center border border-line bg-head text-faint">
            <FileText size={20} aria-hidden="true" />
          </span>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-2">
            <Link to={`/eingangsrechnungen/${d.id}`} className="min-w-0 truncate font-semibold text-blue">
              {d.supplier || "Händler fehlt"}
            </Link>
            <span className="shrink-0 font-semibold tabular-nums">{formatMoney(d.total_gross)}</span>
          </div>
          <div className="text-[12.5px] text-muted">
            {d.day ? formatDate(d.day) : "ohne Datum"} · {d.lines.map((l) => `${Number(l.tax_rate)} %`).join(" + ")}
          </div>
          <div className="text-[12.5px] text-muted">
            {d.lines[0]?.name}
            {account && ` (${account})`}
          </div>
          {d.notes && <div className="text-[12.5px] text-faint">{d.notes}</div>}
        </div>
      </div>
      {large && url && <img src={url} alt={`Beleg ${d.supplier}`} className="w-full border border-line" />}
      {d.errors.map((x) => (
        <span key={x} className="text-[12.5px] text-warn-text">
          {x}
        </span>
      ))}
      {d.warnings.map((x) => (
        <span key={x} className="text-[12.5px] text-muted">
          Hinweis: {x}
        </span>
      ))}
      <ErrorBox message={change.error?.message ?? remove.error?.message} />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Checkbox
          label="Geprüft"
          aria-label={`${d.supplier}, ${formatMoney(d.total_gross)} geprüft`}
          checked={checked && d.errors.length === 0}
          disabled={d.errors.length > 0}
          onChange={(e) => onCheck(e.target.checked)}
        />
        <div className="w-[110px]">
          <Select
            aria-label={`${d.supplier}: bezahlt mit`}
            value={d.paid_with}
            disabled={change.isPending}
            onChange={(e) => change.mutate(e.target.value as PaidWith)}
          >
            {PAID_WITH.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </Select>
        </div>
        <IconButton
          label={`${d.supplier} löschen`}
          onClick={async () => {
            const ok = await dialog.confirm({
              title: "Entwurf löschen?",
              message: "Der Entwurf wird mit dem Foto gelöscht.",
              confirmLabel: "Löschen",
              danger: true,
            });
            if (ok) remove.mutate(undefined);
          }}
        >
          <Trash2 size={16} aria-hidden="true" />
        </IconButton>
      </div>
    </li>
  );
}

/** Adresse für eine Vorschau; wird mit der Datei wieder freigegeben. */
function useObjectUrl(blob: Blob | null): string | null {
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob]);
  useEffect(() => () => (url ? URL.revokeObjectURL(url) : undefined), [url]);
  return url;
}

function useDebounced<T>(value: T, ms = 400): T {
  const [state, setState] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setState(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return state;
}
