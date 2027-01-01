import { Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
  Button,
  Card,
  CardTitle,
  ErrorBox,
  FilterChips,
  http,
  Pagination,
  SearchBar,
  useCan,
  useListParams,
  useQuery,
} from "@auvo/core";

import { groupTasks, type Task, today, useTask, useTasks } from "./api";
import { TaskForm } from "./TaskForm";
import { TaskList } from "./TaskList";

const PAGE = 50;
const OPEN_LIMIT = 500;

/** Alle Aufgaben: offene nach Fälligkeit, erledigte neueste zuerst. */
export function TasksPage() {
  const { get, set, offset, setOffset } = useListParams();
  const canWrite = useCan("aufgaben.write");
  const done = get("ansicht") === "erledigt";
  const q = get("q") ?? "";
  // aus der globalen Suche: diese Aufgabe oben zeigen
  const picked = get("aufgabe");
  const single = useTask(picked);
  const list = useTasks({ view: done ? "done" : "open", q, limit: done ? PAGE : OPEN_LIMIT, offset: done ? offset : 0 });
  const [editing, setEditing] = useState<Task | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [formKey, setFormKey] = useState(0);
  // „Aufgabe“ in der Kundenakte: neues Formular mit diesem Kunden
  const partyId = get("kunde");
  const party = useQuery({
    queryKey: ["parties", "aufgabe", partyId],
    queryFn: () => http.get<{ id: string; display_name: string }>(`/api/parties/${partyId}`),
    enabled: !!partyId,
  });
  // unter 1024 px steht die Liste oben, das Formular öffnet der Knopf „Neue Aufgabe“
  const [formOpen, setFormOpen] = useState(!!partyId);
  const formRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (editing) formRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [editing]);
  const data = list.data;
  const groups = data && !done ? groupTasks(data.tasks, today()) : [];

  function edit(t: Task) {
    setSaved(null);
    setEditing(t);
  }

  function afterSave(t: Task) {
    setSaved(`Gespeichert: ${t.title}`);
    setEditing(null);
    setFormOpen(false);
    setFormKey((k) => k + 1);
    if (partyId) set({ kunde: null });
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="m-0 text-xl font-semibold tracking-tight">Aufgaben</h1>
        {canWrite && !editing && (
          <Button variant="primary" aria-expanded={formOpen} className="lg:hidden" onClick={() => setFormOpen(!formOpen)}>
            <Plus size={15} aria-hidden="true" /> Neue Aufgabe
          </Button>
        )}
      </div>
      <div aria-live="polite" className="empty:hidden">
        {saved && <p className="m-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">{saved}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <SearchBar value={q} onSearch={(v) => set({ q: v, aufgabe: null })} label="Aufgaben durchsuchen" placeholder="Titel, Notiz, Belegnummer" />
        <FilterChips
          label="Ansicht"
          options={[
            { value: undefined, label: "Offen", count: done ? undefined : data?.total },
            { value: "erledigt", label: "Erledigt" },
          ]}
          value={done ? "erledigt" : undefined}
          onChange={(v) => set({ ansicht: v, aufgabe: null })}
        />
      </div>
      <ErrorBox message={list.error?.message ?? single.error?.message ?? party.error?.message} />
      <div className={`grid grid-cols-1 items-start gap-4 ${canWrite ? "lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]" : ""}`}>
        {canWrite && (
          <div ref={formRef} className={formOpen || editing ? "" : "hidden lg:block"}>
            <Card>
              <CardTitle title={editing ? "Aufgabe ändern" : "Neue Aufgabe"} />
              <div className="mt-3">
                {editing ? (
                  <TaskForm key={editing.id} task={editing} onDone={afterSave} onCancel={() => setEditing(null)} />
                ) : (
                  <TaskForm key={`neu-${formKey}-${party.data?.id ?? ""}`} party={party.data} onDone={afterSave} />
                )}
              </div>
            </Card>
          </div>
        )}
        <div className="flex min-w-0 flex-col gap-4">
          {picked && single.data && (
            <Card>
              <CardTitle title="Aus der Suche" />
              <TaskList tasks={[single.data]} onEdit={edit} highlight={editing?.id} />
            </Card>
          )}
          {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
          {data?.tasks.length === 0 && (
            <Card>
              <p className="m-0 text-muted">{q ? "Nichts gefunden." : done ? "Noch nichts erledigt." : "Keine offenen Aufgaben."}</p>
            </Card>
          )}
          {groups.map((g) => (
            <Card key={g.key}>
              <CardTitle title={g.label} sub={String(g.tasks.length)} />
              <div className="mt-2">
                <TaskList tasks={g.tasks} onEdit={edit} highlight={editing?.id} />
              </div>
            </Card>
          ))}
          {!done && data && data.total > data.tasks.length && (
            <p className="m-0 text-muted">
              Gezeigt werden die ersten {data.tasks.length} von {data.total}. Die Suche findet auch die übrigen.
            </p>
          )}
          {done && data && data.tasks.length > 0 && (
            <Card>
              <TaskList tasks={data.tasks} />
              <Pagination offset={offset} limit={PAGE} total={data.total} onChange={setOffset} />
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
