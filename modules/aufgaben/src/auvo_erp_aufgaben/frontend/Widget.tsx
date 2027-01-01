import { ErrorBox, Link, type WidgetProps } from "@auvo/core";

import { useTasks } from "./api";
import { TaskList } from "./TaskList";

/** Dashboard-Widget: heute fällige und überfällige Aufgaben, direkt abhakbar. */
export function DueWidget(_props: WidgetProps) {
  const { data, error } = useTasks({ view: "due", limit: 30 });
  if (error) return <ErrorBox message={error.message} />;
  if (!data) return <p className="m-0 text-muted">…</p>;
  return (
    <div className="flex flex-col gap-2">
      {data.total === 0 ? <p className="m-0 text-muted">Heute ist nichts fällig.</p> : <TaskList tasks={data.tasks} compact />}
      <Link to="/aufgaben" className="text-[12.5px] text-blue">
        {data.total > data.tasks.length ? `Alle ${data.total} fälligen Aufgaben` : "Alle Aufgaben"}
      </Link>
    </div>
  );
}
