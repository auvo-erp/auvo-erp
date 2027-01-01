import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import { useState } from "react";

import {
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  Link,
  Select,
  useCan,
  useMe,
  useSearchParams,
} from "@auvo/core";

import { useYears } from "../eur/api";
import { type Item, type State, useCreateDeadlineTask, useDeadlineTask, useSetDone, useYear, type Year } from "./api";
import { PhoneForm } from "./PhoneForm";
import { RoomsForm } from "./RoomsForm";

const ICON: Record<State, { icon: typeof Info; label: string; cls: string }> = {
  ok: { icon: CheckCircle2, label: "Erledigt", cls: "text-good-text" },
  open: { icon: AlertTriangle, label: "Offen", cls: "text-warn-text" },
  hint: { icon: Info, label: "Hinweis", cls: "text-blue" },
};

/** Jahresabschluss: was für die EÜR eines Jahres noch fehlt (seit 0.69). */
export function YearPage() {
  const [params, setParams] = useSearchParams();
  const years = useYears().data;
  const year = Number(params.get("jahr")) || years?.current || new Date().getFullYear();
  const { data, error, isLoading } = useYear(year);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Jahresabschluss</h1>
          <p className="mt-1 mb-0 text-muted">
            {data ? `${data.year}: ${data.open === 0 ? "nichts mehr offen" : `${data.open} offen`}, ${data.ok} von ${data.total} erledigt.` : " "}
          </p>
        </div>
        <Field label="Steuerjahr">
          {(id) => (
            <Select id={id} value={year} onChange={(e) => setParams({ jahr: e.target.value }, { replace: true })}>
              {[...new Set([...(years?.years ?? []), year])].map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <ErrorBox message={error?.message} />
      {isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {data && (
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(280px,340px)]">
          <div className="flex min-w-0 flex-col gap-4">
            {data.sections.map((s) => (
              <Card key={s.key}>
                <CardTitle title={s.title} />
                <ul className="mt-2 mb-0 flex list-none flex-col p-0">
                  {s.items.map((i) => (
                    // Jahr im Schlüssel: Ein anderes Jahr hat andere Eingaben
                    <Row key={`${data.year}-${i.id}`} item={i} data={data} />
                  ))}
                </ul>
              </Card>
            ))}
          </div>
          <Finish data={data} />
        </div>
      )}
    </div>
  );
}

function Row({ item, data }: { item: Item; data: Year }) {
  const canManage = useCan("buchhaltung.eur.manage");
  const setDone = useSetDone(data.year);
  const [open, setOpen] = useState(false);
  const { icon: Icon, label, cls } = ICON[item.state];
  const helper = item.key === "telefon" || item.key === "raeume";
  const saved = item.key === "telefon" ? data.phone : data.rooms;

  return (
    <li className="flex gap-2.5 border-t border-line-soft py-3 first:border-t-0">
      <Icon size={17} className={`mt-0.5 shrink-0 ${cls}`} aria-label={label} role="img" />
      <div className="min-w-0 flex-1">
        <div className="font-semibold break-words">{item.title}</div>
        {item.details.map((d) => (
          <p key={d} className="mt-1 mb-0 text-[13px] break-words text-muted">
            {d}
          </p>
        ))}
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px] empty:hidden">
          {item.link && (
            <Link to={item.link} className="text-blue">
              {item.link_label}
            </Link>
          )}
          {helper && canManage && (
            <Button variant="ghost" aria-expanded={open} aria-label={`${saved ? "Berechnung ändern" : "Berechnen"}: ${item.title}`} onClick={() => setOpen(!open)}>
              {saved ? "Berechnung ändern" : "Berechnen"}
            </Button>
          )}
          {item.key && canManage && (
            <Checkbox
              label={item.key === "zehn_tage" ? "Geprüft" : "Erledigt oder nicht nötig"}
              aria-label={`Erledigt: ${item.title}`}
              checked={item.done}
              disabled={setDone.isPending}
              onChange={(e) => setDone.mutate({ key: item.key!, done: e.target.checked })}
            />
          )}
        </div>
        <ErrorBox message={setDone.error?.message} />
        {open && item.key === "telefon" && <PhoneForm year={data.year} saved={data.phone} onDone={() => setOpen(false)} />}
        {open && item.key === "raeume" && <RoomsForm year={data.year} saved={data.rooms} onDone={() => setOpen(false)} />}
      </div>
    </li>
  );
}

function Finish({ data }: { data: Year }) {
  const modules = useMe().data?.modules ?? [];
  const canRead = useCan("aufgaben.read");
  const canTasks = useCan("aufgaben.write");
  const tasks = modules.includes("aufgaben") && canRead && canTasks && !!data.deadline;
  const task = useDeadlineTask(data.year, tasks);
  const create = useCreateDeadlineTask();
  return (
    <Card>
      <CardTitle title="Abschließen" sub={`Gewinn ${data.year} bisher: ${formatMoney(data.profit)}`} />
      <ol className="mt-3 mb-0 flex list-decimal flex-col gap-2.5 pl-5 text-[13px]">
        <li>{data.open === 0 ? "Alle Punkte sind erledigt." : "Offene Punkte links erledigen."}</li>
        <li>
          {data.closed_at ? (
            <>EÜR abgeschlossen am {formatDate(data.closed_at)}.</>
          ) : (
            <>
              <Link to={`/buchhaltung?jahr=${data.year}`} className="text-blue">
                EÜR abschließen
              </Link>
              {!data.ended && ` ab dem 1.1.${data.year + 1}`}
            </>
          )}
        </li>
        <li>
          Mit der{" "}
          <Link to={`/buchhaltung/ausfuellhilfe?jahr=${data.year}`} className="text-blue">
            Ausfüllhilfe
          </Link>{" "}
          bei ELSTER eintragen und abschicken.
          {data.deadline && ` Ohne Steuerberater bis ${formatDate(data.deadline)}.`}
        </li>
      </ol>
      {tasks && task.data && (
        <div className="mt-3">
          {task.data.total > 0 ? (
            <p className="m-0 text-[13px] text-muted">
              Die Abgabe steht in deinen{" "}
              <Link to="/aufgaben" className="text-blue">
                Aufgaben
              </Link>
              .
            </p>
          ) : (
            <Button disabled={create.isPending} onClick={() => create.mutate({ year: data.year, due: data.deadline! })}>
              Aufgabe zur Abgabe anlegen
            </Button>
          )}
          <ErrorBox message={create.error?.message} />
        </div>
      )}
      <p className="mt-4 mb-0 text-[12px] text-faint">
        AuVo hilft beim Sammeln und Rechnen, ersetzt aber keine Steuerberatung. Zusätzlich gehören zur Steuererklärung der Mantelbogen und die
        Anlage G.
      </p>
    </Card>
  );
}
