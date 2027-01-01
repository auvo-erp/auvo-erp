// Datenzugriff und Datumsregeln für Aufgaben (/api/aufgaben).
import { formatDate, http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Repeat = "daily" | "weekly" | "monthly" | "yearly";
export type TaskInput = {
  title: string;
  note: string | null;
  due: string | null;
  due_time: string | null;
  important: boolean;
  repeat: Repeat | null;
  party_id: string | null;
};
/** Beleg oder Mail, zu der eine neue Aufgabe gehört */
export type TaskRef = { ref_type: string; ref_id: string };
export type Task = TaskInput & {
  id: string;
  party_name: string | null;
  ref_type: string | null;
  ref_id: string | null;
  ref_label: string | null;
  ref_path: string | null;
  followup: boolean;
  done_at: string | null;
  done_reason: string | null;
};
export type Tasks = { today: string; total: number; tasks: Task[] };
export type TaskFilter = {
  view?: "open" | "due" | "done";
  q?: string;
  party_id?: string;
  ref_type?: string;
  ref_id?: string;
  limit?: number;
  offset?: number;
};

export const REPEAT_LABEL: Record<Repeat, string> = {
  daily: "Täglich",
  weekly: "Wöchentlich",
  monthly: "Monatlich",
  yearly: "Jährlich",
};

const KEY = ["aufgaben"];
const BASE = "/api/aufgaben/tasks";

export function useTasks(filter: TaskFilter) {
  return useQuery({
    queryKey: [...KEY, "liste", filter],
    queryFn: () => http.get<Tasks>(`${BASE}${query(filter)}`),
    placeholderData: (prev) => prev,
  });
}

export function useTask(id: string | undefined) {
  return useQuery({ queryKey: [...KEY, "eine", id], queryFn: () => http.get<Task>(`${BASE}/${id}`), enabled: !!id });
}

function useChange<A, R>(fn: (a: A) => Promise<R>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    // auch nach einem Fehler: Die Aufgabe kann inzwischen anderswo erledigt oder gelöscht sein
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: KEY }),
        client.invalidateQueries({ queryKey: ["menuCounts"] }),
      ]),
  });
}

export function useSaveTask() {
  return useChange(({ id, body, ref }: { id?: string; body: TaskInput; ref?: TaskRef }) =>
    id ? http.put<Task>(`${BASE}/${id}`, body) : http.post<Task>(BASE, { ...body, ...ref }),
  );
}

export function useSetDone() {
  return useChange(({ id, done }: { id: string; done: boolean }) => http.post<Task>(`${BASE}/${id}/${done ? "done" : "reopen"}`, {}));
}

export function useMoveTask() {
  return useChange(({ id, due }: { id: string; due: string }) => http.post<Task>(`${BASE}/${id}/move`, { due }));
}

export function useDeleteTask() {
  return useChange((id: string) => http.del(`${BASE}/${id}`));
}

// ---------- Datum (Tage als "JJJJ-MM-TT") ----------

export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function today(): string {
  return isoDay(new Date());
}

export function addDays(day: string, n: number): string {
  const [y, m, d] = day.split("-").map(Number);
  return isoDay(new Date(y, m - 1, d + n));
}

/** Wochentag, 0 = Montag */
function weekday(day: string): number {
  const [y, m, d] = day.split("-").map(Number);
  return (new Date(y, m - 1, d).getDay() + 6) % 7;
}

/** Schnelle Fälligkeiten ab heute; „nächste Woche“ ist der kommende Montag. */
export function quickDays(from: string): { label: string; day: string }[] {
  return [
    { label: "Heute", day: from },
    { label: "Morgen", day: addDays(from, 1) },
    { label: "In 3 Tagen", day: addDays(from, 3) },
    { label: "Nächste Woche", day: addDays(from, 7 - weekday(from)) },
  ];
}

export type Group = { key: string; label: string; tasks: Task[] };

/** Offene Aufgaben nach Fälligkeit; leere Gruppen fehlen. „Diese Woche“ geht bis Sonntag. */
export function groupTasks(tasks: Task[], now: string): Group[] {
  const sunday = addDays(now, 6 - weekday(now));
  const groups: Group[] = [
    { key: "overdue", label: "Überfällig", tasks: [] },
    { key: "today", label: "Heute", tasks: [] },
    { key: "week", label: "Diese Woche", tasks: [] },
    { key: "later", label: "Später", tasks: [] },
    { key: "none", label: "Ohne Datum", tasks: [] },
  ];
  for (const t of tasks) {
    const i = !t.due ? 4 : t.due < now ? 0 : t.due === now ? 1 : t.due <= sunday ? 2 : 3;
    groups[i].tasks.push(t);
  }
  return groups.filter((g) => g.tasks.length > 0);
}

export function dueText(t: Pick<Task, "due" | "due_time">, now: string): string {
  if (!t.due) return "";
  const day = t.due === now ? "Heute" : t.due === addDays(now, 1) ? "Morgen" : formatDate(t.due);
  return t.due_time ? `${day}, ${t.due_time.slice(0, 5)} Uhr` : day;
}
