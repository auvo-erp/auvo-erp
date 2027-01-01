import { FilePlus2 } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Badge,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  FilterChips,
  type FilterOption,
  formatDate,
  formatMoney,
  http,
  Input,
  Link,
  Pagination,
  SearchBar,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import {
  type Dunning,
  DUNNING_STATUS_LABEL,
  DUNNING_TONE,
  type DunningStatus,
  type ProposalGroup,
  selectionSummary,
  today,
  useDunnings,
  useProposals,
  useRechnungenMutation,
} from "./api";

const PAGE = 50;
const FILTERS: FilterOption<DunningStatus>[] = [
  { value: undefined, label: "Alle" },
  { value: "draft", label: "Entwürfe" },
  { value: "issued", label: "Ausgestellt" },
  { value: "cancelled", label: "Storniert" },
];

export function Dunnings() {
  const canDun = useCan("rechnungen.dunning");
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Mahnungen</h1>
        <p className="mt-1 mb-0 text-muted">
          Mahnlauf: fällige Rechnungen je Kunde und Stufe; daraus Entwürfe anlegen, prüfen, ausstellen oder senden.
        </p>
      </div>
      {canDun && <DunningRun />}
      <DunningTable />
    </div>
  );
}

function DunningRun() {
  const navigate = useNavigate();
  const [on, setOn] = useState(today);
  const proposals = useProposals(on, !!on);
  const groups = proposals.data ?? [];
  // abgewählte Rechnungen merken (neu vorgeschlagene sind gewählt)
  const [deselected, setDeselected] = useState<Set<string>>(() => new Set());
  const selected = new Set(groups.flatMap((g) => g.items.map((i) => i.invoice_id)).filter((id) => !deselected.has(id)));
  const summary = selectionSummary(groups, selected);
  const [message, setMessage] = useState<string | null>(null);
  const create = useRechnungenMutation((body: unknown) => http.post<Dunning[]>("/api/rechnungen/dunnings", body));

  function toggle(ids: string[], on: boolean) {
    setDeselected((prev) => {
      const next = new Set(prev);
      for (const id of ids) {
        if (on) next.delete(id);
        else next.add(id);
      }
      return next;
    });
  }

  async function createDrafts() {
    setMessage(null);
    try {
      const created = await create.mutateAsync({ invoice_ids: [...selected], dunning_date: on });
      setDeselected(new Set());
      if (created.length === 1) navigate(`/rechnungen/mahnungen/${created[0].id}`);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Mahnlauf"
        sub="Ohne Rechnungen mit Mahnsperre (an der Rechnung oder am Kunden: eigenes Feld „mahnsperre“) und ohne Rechnungen in Entwürfen."
      />
      <div className="grid items-start gap-3 md:grid-cols-[200px_1fr]">
        <Field label="Mahndatum" hint="fällig bis zu diesem Tag">
          {(id) => <Input id={id} type="date" value={on} onChange={(e) => setOn(e.target.value)} />}
        </Field>
      </div>
      {proposals.isError && <ErrorBox message={proposals.error.message} />}
      {proposals.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {proposals.data && groups.length === 0 && <p className="m-0 text-muted">Keine Rechnungen zu mahnen.</p>}
      {groups.map((g) => (
        <ProposalCard key={`${g.party_id}-${g.level}`} group={g} selected={selected} onToggle={toggle} />
      ))}
      <ErrorBox message={message} />
      {groups.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-muted">
            {summary.invoices} Rechnungen in {summary.dunnings} Mahnungen · {formatMoney(summary.total)}
          </span>
          <Button variant="primary" onClick={createDrafts} disabled={summary.invoices === 0 || create.isPending}>
            <FilePlus2 size={15} aria-hidden="true" /> Entwürfe anlegen
          </Button>
        </div>
      )}
    </Card>
  );
}

function ProposalCard({
  group,
  selected,
  onToggle,
}: {
  group: ProposalGroup;
  selected: Set<string>;
  onToggle: (ids: string[], on: boolean) => void;
}) {
  const ids = group.items.map((i) => i.invoice_id);
  const all = ids.every((id) => selected.has(id));
  return (
    <div className="border border-line-soft bg-head p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Checkbox
          label={`${group.party_name} · ${group.level_name}${group.consumer ? " · Privatkunde" : ""}`}
          checked={all}
          onChange={(e) => onToggle(ids, e.target.checked)}
        />
        <span className="font-semibold tabular-nums">{formatMoney(group.total)}</span>
      </div>
      <table className="mt-2 w-full border-collapse text-[12.5px]">
        <thead>
          <tr className="text-left text-[11px] tracking-[0.08em] text-muted">
            <th className="w-8 py-1 font-semibold">
              <span className="sr-only">Auswahl</span>
            </th>
            <th className="py-1 font-semibold">RECHNUNG</th>
            <th className="py-1 font-semibold">FÄLLIG</th>
            <th className="py-1 text-right font-semibold">OFFEN</th>
            <th className="py-1 text-right font-semibold">ZINSEN</th>
            <th className="py-1 text-right font-semibold">PAUSCHALE</th>
          </tr>
        </thead>
        <tbody>
          {group.items.map((i) => (
            <tr key={i.invoice_id} className="border-t border-line-soft">
              <td className="py-1.5">
                <input
                  type="checkbox"
                  aria-label={`Rechnung ${i.invoice_number} mahnen`}
                  checked={selected.has(i.invoice_id)}
                  onChange={(e) => onToggle([i.invoice_id], e.target.checked)}
                  className="size-4 accent-[var(--color-accent)]"
                />
              </td>
              <td className="py-1.5">
                <Link to={`/rechnungen/${i.invoice_id}`} className="font-mono text-text no-underline hover:text-accent">
                  {i.invoice_number}
                </Link>
              </td>
              <td className="py-1.5 text-muted">{formatDate(i.due_date)}</td>
              <td className="py-1.5 text-right tabular-nums">{formatMoney(i.open_amount)}</td>
              <td className="py-1.5 text-right tabular-nums text-muted">
                {Number(i.interest) ? `${formatMoney(i.interest)} (${i.interest_days} T.)` : "–"}
              </td>
              <td className="py-1.5 text-right tabular-nums text-muted">
                {Number(i.flat_fee) ? formatMoney(i.flat_fee) : "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {Number(group.fee) > 0 && <p className="mt-1 mb-0 text-[12px] text-muted">Mahngebühr {formatMoney(group.fee)}</p>}
    </div>
  );
}

function DunningTable() {
  const list = useListParams();
  const status = list.get("status") as DunningStatus | undefined;
  const q = list.get("q") ?? "";
  const offset = list.offset;
  const { data, isLoading, isError, error, isFetching } = useDunnings({ status, q: q || undefined, limit: PAGE, offset });

  return (
    <>
      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar value={q} onSearch={(v) => list.set({ q: v })} label="Mahnungen durchsuchen" placeholder="Nummer, Kunde …" />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => list.set({ status: v })} />
      </div>
      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[720px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NR.</th>
              <th className="px-3 py-2.5 font-semibold">KUNDE / STUFE</th>
              <th className="px-3 py-2.5 font-semibold">DATUM</th>
              <th className="px-3 py-2.5 font-semibold">FRIST</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-4 py-2.5 text-right font-semibold">BETRAG</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-muted">
                  {status || q ? "Keine Treffer." : "Noch keine Mahnungen."}
                </td>
              </tr>
            )}
            {data?.items.map((x) => (
              <tr key={x.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{x.number ?? "–"}</td>
                <td className="px-3 py-3">
                  <Link to={`/rechnungen/mahnungen/${x.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {x.party_name}
                  </Link>
                  <div className="text-[12px] text-faint">{x.level_name}</div>
                </td>
                <td className="px-3 py-3 text-muted">{formatDate(x.dunning_date)}</td>
                <td className="px-3 py-3 text-muted">{formatDate(x.deadline)}</td>
                <td className="px-3 py-3">
                  <Badge tone={DUNNING_TONE[x.status]}>{DUNNING_STATUS_LABEL[x.status]}</Badge>
                  {x.sent_at && <div className="mt-0.5 text-[12px] text-faint">versendet {formatDate(x.sent_at)}</div>}
                </td>
                <td className="px-4 py-3 text-right font-semibold tabular-nums">{formatMoney(x.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && (
          <div className="border-t border-line-soft px-4 py-2 text-[12.5px] empty:hidden">
            <Pagination offset={offset} limit={PAGE} total={data.total} onChange={list.setOffset} />
          </div>
        )}
      </Card>
    </>
  );
}
