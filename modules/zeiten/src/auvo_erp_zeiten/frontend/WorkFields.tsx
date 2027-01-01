import { X } from "lucide-react";
import { useId, useState } from "react";

import { Field, IconButton, Input, orNull, PartyPicker, Select, useCan, useMe } from "@auvo/core";

import { type Entry, type OrderChoice, useActivities, useOrderChoices, type WorkInput } from "./api";

type OrderRef = { id: string; number: string | null; party_name: string | null };
type PartyRef = { id: string; display_name: string };

/** Woran gearbeitet wird: Tätigkeit, Auftrag oder Kunde, Notiz. */
export type Work = { activity: string; order: OrderRef | null; party: PartyRef | null; note: string };

export const NO_WORK: Work = { activity: "", order: null, party: null, note: "" };

export function workOf(e: Entry): Work {
  return {
    activity: e.activity_id,
    order: e.order_id ? { id: e.order_id, number: e.order_number, party_name: e.party_name } : null,
    party: !e.order_id && e.party_id ? { id: e.party_id, display_name: e.party_name ?? "" } : null,
    note: e.note ?? "",
  };
}

export function workInput(w: Work): WorkInput {
  return {
    activity_id: w.activity,
    note: orNull(w.note),
    order_id: w.order?.id ?? null,
    party_id: w.order ? null : (w.party?.id ?? null),
  };
}

export function WorkFields({
  value,
  onChange,
  errors = {},
  fixedOrder = false,
  emptyActivity,
}: {
  value: Work;
  onChange: (w: Work) => void;
  errors?: Record<string, string>;
  /** am Auftrag: Bezug steht fest */
  fixedOrder?: boolean;
  /** Text für „keine gewählt“, z. B. an der Uhr „Zuletzt benutzte“ */
  emptyActivity: string;
}) {
  const activities = useActivities().data ?? [];
  const canParties = useCan("parties.read");
  const canOrders = useCan("auftraege.read");
  const hasOrders = useMe().data?.modules.includes("auftraege") && canOrders;
  return (
    <>
      <Field label="Tätigkeit" error={errors.activity_id}>
        {(id) => (
          <Select id={id} value={value.activity} onChange={(e) => onChange({ ...value, activity: e.target.value })}>
            <option value="">{emptyActivity}</option>
            {activities
              .filter((a) => a.active || a.id === value.activity)
              .map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
          </Select>
        )}
      </Field>
      {!fixedOrder && hasOrders && (
        <OrderPicker value={value.order} error={errors.order_id} onChange={(order) => onChange({ ...value, order })} />
      )}
      {!fixedOrder && !value.order && canParties && (
        <PartyPicker
          label="Kunde"
          hint="freiwillig, z. B. für ein Angebot"
          value={value.party}
          error={errors.party_id}
          onChange={(p) => onChange({ ...value, party: p && { id: p.id, display_name: p.display_name } })}
        />
      )}
      <Field label="Notiz" error={errors.note}>
        {(id) => (
          <Input id={id} maxLength={2000} value={value.note} onChange={(e) => onChange({ ...value, note: e.target.value })} />
        )}
      </Field>
    </>
  );
}

/** Auftrag wählen: beim Hineinklicken die offenen, mit Suche auch erledigte. */
function OrderPicker({
  value,
  onChange,
  error,
}: {
  value: OrderRef | null;
  onChange: (o: OrderRef | null) => void;
  error?: string;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();
  const hits = useOrderChoices(q.trim(), open);
  const items = hits.data ?? [];

  if (value)
    return (
      <Field label="Auftrag" error={error}>
        {() => (
          <div className="flex min-h-[38px] items-center gap-2">
            <span className="font-semibold">
              <span className="font-mono text-[12.5px]">{value.number ?? "Entwurf"}</span> {value.party_name}
            </span>
            <IconButton label="Auftrag entfernen" onClick={() => onChange(null)}>
              <X size={15} aria-hidden="true" />
            </IconButton>
          </div>
        )}
      </Field>
    );

  function pick(o: OrderChoice) {
    onChange({ id: o.id, number: o.number, party_name: o.party_name });
    setQ("");
    setOpen(false);
  }

  return (
    <Field label="Auftrag" hint="freiwillig" error={error}>
      {(fid) => (
        <div className="relative">
          <Input
            id={fid}
            type="search"
            role="combobox"
            autoComplete="off"
            aria-expanded={open}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={open && items[active] ? `${listId}-${items[active].id}` : undefined}
            value={q}
            placeholder="Nummer, Betreff oder Kunde"
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            onChange={(e) => {
              setQ(e.target.value);
              setActive(0);
              setOpen(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setOpen(true);
                setActive((i) => Math.min(i + 1, items.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter" && open && items[active]) {
                e.preventDefault();
                pick(items[active]);
              } else if (e.key === "Escape") setOpen(false);
            }}
          />
          {open && (
            <div
              id={listId}
              role="listbox"
              aria-label="Aufträge"
              className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto border border-line bg-panel p-1 shadow-lg"
            >
              {hits.isLoading && <p className="m-0 px-3 py-2 text-muted">Sucht …</p>}
              {hits.data && items.length === 0 && (
                <p className="m-0 px-3 py-2 text-muted">{q.trim() ? "Nichts gefunden." : "Keine offenen Aufträge."}</p>
              )}
              {items.map((o, i) => (
                <div
                  key={o.id}
                  id={`${listId}-${o.id}`}
                  role="option"
                  tabIndex={-1}
                  aria-selected={i === active}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pick(o)}
                  onKeyDown={(e) => e.key === "Enter" && pick(o)}
                  className={`cursor-pointer px-3 py-2 ${i === active ? "bg-card-hover" : ""}`}
                >
                  <span className="font-mono text-[12px] text-muted">{o.number ?? "Entwurf"}</span> {o.party_name}
                  {o.subject && <div className="truncate text-[12px] text-muted">{o.subject}</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </Field>
  );
}
