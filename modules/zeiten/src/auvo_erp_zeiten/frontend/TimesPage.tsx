import { Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button, Card, CardTitle, ErrorBox, FilterChips, Pagination, useCan, useListParams } from "@auvo/core";

import { type Entry, useEntries } from "./api";
import { EntryForm } from "./EntryForm";
import { EntryList } from "./EntryList";
import { formatMinutes, range, type RangeKey, RANGES, today } from "./time";
import { TimerCard } from "./TimerCard";

const PAGE = 100;
const CHIPS = RANGES.filter((r) => !r.key.includes("jahr"));

/** Zeiten erfassen: Stoppuhr, nachtragen, Liste nach Tagen. */
export function TimesPage() {
  const { get, set, offset, setOffset } = useListParams();
  const canWrite = useCan("zeiten.write");
  const chosen = CHIPS.find((r) => r.key === get("zeitraum"))?.key;
  const all = get("zeitraum") === "alle";
  const key: RangeKey = chosen ?? "woche";
  const list = useEntries({ ...(all ? {} : range(key, today())), limit: PAGE, offset });
  const [editing, setEditing] = useState<Entry | null>(null);
  const [open, setOpen] = useState(false);
  const formRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (editing) formRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [editing]);
  const data = list.data;

  function close() {
    setEditing(null);
    setOpen(false);
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Zeiten</h1>
      <div className={`grid grid-cols-1 items-start gap-4 ${canWrite ? "lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]" : ""}`}>
        {canWrite && (
          <div className="flex min-w-0 flex-col gap-4">
            <TimerCard />
            <div ref={formRef}>
              {editing || open ? (
                <Card>
                  <CardTitle title={editing ? "Zeit ändern" : "Zeit nachtragen"} />
                  <div className="mt-3">
                    <EntryForm key={editing?.id ?? "neu"} entry={editing ?? undefined} onDone={close} onCancel={close} />
                  </div>
                </Card>
              ) : (
                <Button className="w-full" onClick={() => setOpen(true)}>
                  <Plus size={15} aria-hidden="true" /> Zeit nachtragen
                </Button>
              )}
            </div>
          </div>
        )}
        <Card>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <FilterChips
              label="Zeitraum"
              options={[...CHIPS.map((r) => ({ value: r.key === "woche" ? undefined : r.key, label: r.label })), { value: "alle", label: "Alle" }]}
              value={all ? "alle" : key === "woche" ? undefined : key}
              onChange={(v) => set({ zeitraum: v })}
            />
            {data && <strong className="tabular-nums">{formatMinutes(data.minutes)}</strong>}
          </div>
          <ErrorBox message={list.error?.message} />
          {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
          {data?.total === 0 && <p className="m-0 text-muted">In diesem Zeitraum ist noch nichts erfasst.</p>}
          {data && data.total > 0 && (
            <>
              <EntryList entries={data.entries} onEdit={setEditing} />
              {data.total > PAGE && <Pagination offset={offset} limit={PAGE} total={data.total} onChange={setOffset} />}
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
