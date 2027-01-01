import { Plus } from "lucide-react";
import { useState } from "react";

import { Button, Card, CardTitle, ErrorBox, useCan, useNavigate } from "@auvo/core";

import { type Task, type TaskFilter, type TaskRef, useTasks } from "./api";
import { TaskForm } from "./TaskForm";
import { TaskList } from "./TaskList";

/** Offene und erledigte Aufgaben zu einem Beleg oder einer Mail, dazu anlegen und ändern. */
function TasksCard({ filter, taskRef }: { filter: TaskFilter; taskRef?: TaskRef }) {
  const canWrite = useCan("aufgaben.write");
  const open = useTasks({ ...filter, view: "open" });
  const done = useTasks({ ...filter, view: "done", limit: 20 });
  // "neu" oder die Aufgabe, die gerade geändert wird
  const [form, setForm] = useState<Task | "neu" | null>(null);
  const close = () => setForm(null);
  const context = taskRef ? "ref" : "party";
  const empty = open.data?.total === 0 && done.data?.total === 0;

  // in der Kundenakte ohne Aufgaben keine leere Karte, dort gibt es den Knopf „Aufgabe“
  if (!taskRef && (empty || !open.data)) return null;

  return (
    <Card>
      <div className="flex items-start justify-between gap-3">
        <CardTitle title="Aufgaben" />
        {canWrite && taskRef && !form && (
          <Button onClick={() => setForm("neu")}>
            <Plus size={15} aria-hidden="true" /> Aufgabe
          </Button>
        )}
      </div>
      <ErrorBox message={open.error?.message ?? done.error?.message} />
      {form && (
        <div className="my-3 border border-line p-3">
          {form === "neu" ? (
            <TaskForm taskRef={taskRef} onDone={close} onCancel={close} />
          ) : (
            <TaskForm key={form.id} task={form} onDone={close} onCancel={close} />
          )}
        </div>
      )}
      {empty && !form && <p className="mt-2 mb-0 text-muted">Noch keine Aufgaben.</p>}
      <div className="mt-2">
        <TaskList tasks={open.data?.tasks ?? []} onEdit={setForm} hideContext={context} />
      </div>
      {!!done.data?.total && (
        <details className="mt-2">
          <summary className="cursor-pointer text-muted">Erledigt ({done.data.total})</summary>
          <TaskList tasks={done.data.tasks} hideContext={context} />
        </details>
      )}
    </Card>
  );
}

export function PartyTasks({ partyId }: { partyId: string }) {
  return <TasksCard filter={{ party_id: partyId }} />;
}

/** Karte bzw. Tab auf der Seite eines anderen Moduls, z. B. am Angebot. */
export function refTasks(refType: string) {
  return function RefTasks({ id }: { id: string }) {
    const taskRef = { ref_type: refType, ref_id: id };
    return <TasksCard filter={taskRef} taskRef={taskRef} />;
  };
}

/** Knopf in der Kopfzeile der Kundenakte. */
export function PartyTaskButton({ partyId }: { partyId: string }) {
  const navigate = useNavigate();
  return (
    <Button onClick={() => navigate(`/aufgaben?kunde=${partyId}`)}>
      <Plus size={15} aria-hidden="true" /> Aufgabe
    </Button>
  );
}
