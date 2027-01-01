import { Printer, Trash2, Upload } from "lucide-react";
import { Fragment, useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatMoney,
  formatNumber,
  fromInput,
  IconButton,
  Input,
  Link,
  saveBlob,
  Select,
  toInput,
  useCan,
} from "@auvo/core";

import {
  type AssortmentInput,
  type AssortmentRow,
  clearLeftovers,
  copyAssortment,
  errorText,
  fetchVariants,
  type ItemHit,
  type Market,
  printBlob,
  type PrintKind,
  pushAssortment,
  removeAssortment,
  saveAssortment,
  useAssortment,
  useLeftovers,
  useMarketMutation,
  useMarkets,
} from "./api";
import { Hint } from "./Hint";
import { ItemSearch } from "./ItemSearch";
import { type Choice, VariantQuantities } from "./Variants";

const APP = {
  missing: { tone: "neutral", label: "nicht in der App" },
  current: { tone: "good", label: "in der App" },
  changed: { tone: "warn", label: "geändert" },
} as const;

/** Sortiment mit Mengen und Marktpreisen, Übertragung in die App, Drucksachen. */
export function Preparation({ market }: { market: Market }) {
  const canWrite = useCan("maerkte.write");
  const assortment = useAssortment(market.id);
  const [message, setMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const save = useMarketMutation(saveAssortment);
  const push = useMarketMutation(pushAssortment);
  const rows = assortment.data ?? [];
  const waiting = rows.filter((r) => r.app !== "current" && !r.archived).length;

  async function run<T>(action: () => Promise<T>, done?: (result: T) => string) {
    setMessage(null);
    setNotice(null);
    try {
      const result = await action();
      if (done) setNotice(done(result));
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  async function choose(id: string, name: string) {
    const variants = await fetchVariants(id);
    if (variants.length) setChoice({ name, variants });
    else setMessage(`${name} hat keine verkäuflichen Varianten.`);
  }

  function add(hit: ItemHit) {
    setChoice(null);
    if (hit.has_variants) {
      void run(() => choose(hit.id, hit.name));
      return;
    }
    if (rows.some((r) => r.item_id === hit.id)) {
      setNotice(`${hit.name} steht schon in der Liste.`);
      return;
    }
    void run(() => save.mutateAsync({ id: market.id, itemId: hit.id, body: { quantity: "1", price: null, packed: false } }));
  }

  return (
    <div className="flex flex-col gap-4">
      <ErrorBox message={message ?? assortment.error?.message} />
      {notice && <Hint tone="good">{notice}</Hint>}
      <Card className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <CardTitle title="Sortiment" sub="Was mitkommt, wie viel und zu welchem Preis. Ohne Marktpreis gilt der Artikelpreis." />
          {canWrite && rows.length > 0 && (
            <Button
              variant="primary"
              disabled={push.isPending}
              onClick={() =>
                void run(
                  () => push.mutateAsync(market.id),
                  (r) => `In die App übertragen: ${r.created} neu, ${r.updated} geändert, ${r.unchanged} unverändert.`,
                )
              }
            >
              <Upload size={15} aria-hidden="true" /> {push.isPending ? "Überträgt …" : waiting ? `In die App übertragen (${waiting})` : "In die App übertragen"}
            </Button>
          )}
        </div>
        {canWrite && <ItemSearch label="Artikel zum Sortiment hinzufügen" grouped disabled={save.isPending} onSelect={add} />}
        {choice && (
          <VariantQuantities
            key={choice.variants[0].id}
            marketId={market.id}
            choice={choice}
            rows={rows}
            onError={setMessage}
            onClose={() => setChoice(null)}
          />
        )}
        {assortment.isLoading && <p className="m-0 text-muted">Lädt …</p>}
        {assortment.data?.length === 0 && (
          <>
            <p className="m-0 text-muted">Noch keine Artikel ausgewählt.</p>
            {canWrite && (
              <CopyFrom market={market} onCopy={(fn) => void run(fn, (r) => (r.added ? `${r.added} Artikel übernommen.` : "Dort gibt es keine Artikel."))} />
            )}
          </>
        )}
        {rows.length > 0 && (
          <ul className="m-0 list-none p-0">
            {rows.map((r, i) => (
              <Fragment key={`${r.item_id}|${r.quantity}|${r.price}`}>
                {r.parent_id && r.parent_id !== rows[i - 1]?.parent_id && (
                  <li className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-2.5 pb-1">
                    <div>
                      <Link to={`/artikel/${r.parent_id}`}>
                        <b>{r.parent_name}</b>
                      </Link>
                      {r.single && <div className="text-[12.5px] text-muted">{r.single}, deshalb wird jede Variante ein eigenes Produkt.</div>}
                    </div>
                    {canWrite && (
                      <Button aria-label={`Varianten von ${r.parent_name} wählen`} onClick={() => void run(() => choose(r.parent_id!, r.parent_name ?? r.name))}>
                        Varianten wählen
                      </Button>
                    )}
                  </li>
                )}
                <Row market={market} row={r} canWrite={canWrite} onError={setMessage} />
              </Fragment>
            ))}
          </ul>
        )}
        {canWrite && rows.length > 0 && (
          <p className="m-0 text-[12.5px] text-muted">
            Varianten eines Artikels werden in der App ein Produkt, mit genau den Varianten aus dieser Liste. Zusätzlich legt das ERP „Sonstiges“ (Betrag
            frei eingeben) und „Anzahlung“ an. Ganze Produkte löscht es in der App nicht.
          </p>
        )}
        <Leftovers canWrite={canWrite} onError={setMessage} />
      </Card>
      <Printing market={market} empty={rows.length === 0} onError={setMessage} />
    </div>
  );
}

/** Vor 0.82 einzeln übertragene Varianten, die in der App jetzt doppelt stehen. */
function Leftovers({ canWrite, onError }: { canWrite: boolean; onError: (m: string | null) => void }) {
  const found = useLeftovers().data ?? [];
  const clear = useMarketMutation(clearLeftovers);
  if (found.length === 0) return null;
  return (
    <Hint tone="warn">
      <p className="m-0">Diese Varianten stehen in der App noch zusätzlich als einzelne Produkte. Bitte lösche sie dort von Hand:</p>
      <ul className="my-2 pl-5">
        {found.map((f) => (
          <li key={f.number}>
            {f.name} <span className="font-mono text-[12px]">{f.number}</span>
          </li>
        ))}
      </ul>
      {canWrite && (
        <Button disabled={clear.isPending} onClick={() => clear.mutate(undefined, { onError: (err) => onError(errorText(err)) })}>
          In der App gelöscht
        </Button>
      )}
    </Hint>
  );
}

function CopyFrom({ market, onCopy }: { market: Market; onCopy: (fn: () => Promise<{ added: number }>) => void }) {
  const others = (useMarkets().data ?? []).filter((m) => m.id !== market.id);
  const [from, setFrom] = useState("");
  const copy = useMarketMutation(copyAssortment);
  if (others.length === 0) return null;
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Field label="Oder von einem anderen Markt übernehmen">
        {(id) => (
          <Select id={id} value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">Bitte wählen …</option>
            {others.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name} ({m.date_from.slice(0, 4)})
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Button disabled={!from || copy.isPending} onClick={() => onCopy(() => copy.mutateAsync({ id: market.id, from }))}>
        Übernehmen
      </Button>
    </div>
  );
}

function Row({ market, row, canWrite, onError }: { market: Market; row: AssortmentRow; canWrite: boolean; onError: (m: string | null) => void }) {
  const [quantity, setQuantity] = useState(toInput(row.quantity));
  const [price, setPrice] = useState(toInput(row.price));
  const save = useMarketMutation(saveAssortment);
  const remove = useMarketMutation(removeAssortment);
  const short = row.stock !== null && Number(row.stock) < Number(row.quantity) - Number(row.sold);

  async function store(patch: Partial<AssortmentInput>) {
    onError(null);
    const body = { quantity: row.quantity, price: row.price, packed: row.packed, ...patch };
    try {
      await save.mutateAsync({ id: market.id, itemId: row.item_id, body });
    } catch (err) {
      onError(`${row.name}: ${errorText(err)}`);
    }
  }

  function leave() {
    const q = fromInput(quantity);
    const p = fromInput(price);
    if (q === null || !(Number(q) > 0) || (p !== null && !(Number(p) >= 0))) {
      onError(`${row.name}: Bitte Menge und Preis als Zahl eingeben.`);
      return;
    }
    if (Number(q) === Number(row.quantity) && (p === null ? row.price === null : row.price !== null && Number(p) === Number(row.price))) return;
    void store({ quantity: q, price: p });
  }

  return (
    <li className={`flex flex-wrap items-center gap-x-4 gap-y-2 py-2.5 ${row.parent_id ? "pl-4" : "border-t border-line-soft"}`}>
      <div className="min-w-[200px] flex-1">
        <Link to={`/artikel/${row.item_id}`}>
          <span className="font-mono text-[12px]">{row.number}</span> {row.variant_label ?? row.name}
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">
          <Badge tone={APP[row.app].tone}>{APP[row.app].label}</Badge>
          {row.archived && <Badge tone="warn">archiviert</Badge>}
          {row.stock !== null && <span className={short ? "text-warn-text" : ""}>Bestand {formatNumber(row.stock)}</span>}
          {Number(row.sold) !== 0 && <span>verkauft {formatNumber(row.sold)}</span>}
        </div>
      </div>
      {canWrite ? (
        <>
          <label className="flex w-24 flex-col gap-1 text-[12px] text-muted">
            Menge ({row.unit})
            <Input
              inputMode="decimal"
              aria-label={`Menge ${row.name}`}
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              onBlur={leave}
            />
          </label>
          <label className="flex w-28 flex-col gap-1 text-[12px] text-muted">
            Marktpreis (€)
            <Input
              inputMode="decimal"
              aria-label={`Marktpreis ${row.name}`}
              placeholder={toInput(row.item_price)}
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              onBlur={leave}
            />
          </label>
          <label className="flex items-center gap-1.5 text-[13px]">
            <input
              type="checkbox"
              className="accent-accent"
              aria-label={`${row.name} gepackt`}
              checked={row.packed}
              disabled={save.isPending}
              onChange={(e) => void store({ packed: e.target.checked })}
            />
            gepackt
          </label>
          <IconButton
            label={`${row.name} entfernen`}
            onClick={() => remove.mutate({ id: market.id, itemId: row.item_id }, { onError: (err) => onError(errorText(err)) })}
          >
            <Trash2 size={15} aria-hidden="true" />
          </IconButton>
        </>
      ) : (
        <span className="tabular-nums">
          {formatNumber(row.quantity)} {row.unit} · {formatMoney(row.price ?? row.item_price)}
        </span>
      )}
    </li>
  );
}

const PRINTS: { kind: PrintKind; label: string; hint: string; counted?: boolean }[] = [
  { kind: "packliste", label: "Packliste", hint: "Sortiment zum Abhaken" },
  { kind: "preisschilder", label: "Preisschilder", hint: "zum Ausschneiden, eines je Artikel und Preis" },
  { kind: "bestellzettel", label: "Bestellzettel", hint: "nummeriert, zweifach", counted: true },
  { kind: "notbelege", label: "Notbelege", hint: "falls App oder Internet ausfallen, zweifach", counted: true },
];

function Printing({ market, empty, onError }: { market: Market; empty: boolean; onError: (m: string | null) => void }) {
  const [count, setCount] = useState("20");
  const [busy, setBusy] = useState<PrintKind | null>(null);
  const number = Math.min(100, Math.max(1, Math.round(Number(count)) || 20));

  async function print(kind: PrintKind, label: string) {
    onError(null);
    setBusy(kind);
    try {
      saveBlob(await printBlob(market.id, kind, number), `${label} ${market.name}.pdf`);
    } catch (err) {
      onError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Drucken" sub="Als PDF. Die Vorlagen kannst du unter System durch eigene ersetzen." />
      <ul className="m-0 list-none p-0">
        {PRINTS.map((p) => (
          <li key={p.kind} className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft py-2.5">
            <div>
              <b>{p.label}</b>
              <div className="text-[12.5px] text-muted">{p.hint}</div>
            </div>
            <div className="flex items-center gap-2">
              {p.counted && (
                <span className="w-20">
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    aria-label={`Anzahl ${p.label}`}
                    value={count}
                    onChange={(e) => setCount(e.target.value)}
                  />
                </span>
              )}
              <Button disabled={busy !== null || (!p.counted && empty)} onClick={() => void print(p.kind, p.label)}>
                <Printer size={15} aria-hidden="true" /> {busy === p.kind ? "Erstellt …" : `${p.label} drucken`}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
