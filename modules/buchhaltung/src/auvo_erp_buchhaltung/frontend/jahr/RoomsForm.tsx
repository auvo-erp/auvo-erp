import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, FieldAction, formatMoney, IconButton, Input, Select, toInput } from "@auvo/core";

import { areaShare, type Office, positive, type RoomsInput, useSaveHelper, whole } from "./api";

const COSTS = ["Miete", "Nebenkosten", "Strom", "Heizung"];
const YEARLY = 1260;

const OFFICE: Record<Office, { label: string; hint?: string }> = {
  none: { label: "Kein Büro ansetzen" },
  yearly: {
    label: "Jahrespauschale 1.260 €",
    hint: "Nur für einen eigenen Raum, fast nur betrieblich genutzt, der der Mittelpunkt deiner ganzen Arbeit ist.",
  },
  costs: {
    label: "Tatsächliche Kosten nach Fläche",
    hint: "Gleiche Bedingungen wie bei der Jahrespauschale. Die Kosten laufend und getrennt aufzeichnen.",
  },
  daily: {
    label: "Tagespauschale 6 € je Tag",
    hint: "Auch ohne eigenen Raum. Für Tage, an denen du überwiegend zu Hause gearbeitet hast oder sonst keinen Arbeitsplatz hast. Tage aufschreiben, höchstens 1.260 € im Jahr.",
  },
};

/** Werkstatt und Büro in der eigenen Wohnung oder im eigenen Haus. */
export function RoomsForm({ year, saved, onDone }: { year: number; saved: RoomsInput | null; onDone: () => void }) {
  const [costs, setCosts] = useState(() =>
    saved?.costs.length ? saved.costs.map((c) => ({ name: c.name, amount: toInput(c.amount) })) : COSTS.map((name) => ({ name, amount: "" })),
  );
  const [f, setF] = useState(() => ({
    total: toInput(saved?.total_area),
    workshop: toInput(saved?.workshop_area),
    workshopMonths: String(saved?.workshop_months ?? 12),
    office: saved?.office ?? ("none" as Office),
    officeArea: toInput(saved?.office_area),
    officeMonths: String(saved?.office_months ?? 12),
    days: saved?.office_days ? String(saved.office_days) : "",
  }));
  const [message, setMessage] = useState<string | null>(null);
  const save = useSaveHelper<RoomsInput>(year, "raeume");
  const set = (changes: Partial<typeof f>) => setF((old) => ({ ...old, ...changes }));

  const used = costs.filter((c) => c.amount.trim());
  const sum = used.reduce((s, c) => s + Number(positive(c.amount) ?? 0), 0);
  const hasWorkshop = f.workshop.trim() !== "";
  const needsCosts = hasWorkshop || f.office === "costs";
  const workshop = hasWorkshop ? areaShare(sum, f.workshop, f.total, f.workshopMonths) : 0;
  const office = {
    none: 0,
    yearly: Math.round((YEARLY * 100 * (whole(f.officeMonths, 12) ?? 0)) / 12) / 100,
    costs: areaShare(sum, f.officeArea, f.total, f.officeMonths),
    daily: Math.min(6 * (whole(f.days, 366) ?? 0), YEARLY),
  }[f.office];

  async function send(data: RoomsInput | null) {
    setMessage(null);
    try {
      await save.mutateAsync(data);
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!hasWorkshop && f.office === "none") return setMessage("Fläche der Werkstatt angeben oder beim Büro etwas auswählen.");
    if (needsCosts) {
      if (!used.length || used.some((c) => !c.name.trim() || !positive(c.amount)))
        return setMessage("Kosten für das ganze Jahr angeben, je Zeile Bezeichnung und Betrag.");
      if (!positive(f.total)) return setMessage("Gesamtfläche in m² angeben.");
    }
    if (hasWorkshop && (!positive(f.workshop) || !whole(f.workshopMonths, 12)))
      return setMessage("Werkstatt: Fläche in m² und Monate (1 bis 12) angeben.");
    if (f.office === "costs" && !positive(f.officeArea)) return setMessage("Büro: Fläche in m² angeben.");
    if ((f.office === "costs" || f.office === "yearly") && !whole(f.officeMonths, 12)) return setMessage("Büro: Monate (1 bis 12) angeben.");
    if (f.office === "daily" && !whole(f.days, 366)) return setMessage("Büro: Zahl der Tage angeben.");
    void send({
      costs: needsCosts ? used.map((c) => ({ name: c.name.trim(), amount: positive(c.amount)! })) : [],
      total_area: needsCosts ? positive(f.total) : null,
      workshop_area: hasWorkshop ? positive(f.workshop) : null,
      workshop_months: whole(f.workshopMonths, 12) ?? 12,
      office: f.office,
      office_area: f.office === "costs" ? positive(f.officeArea) : null,
      office_months: whole(f.officeMonths, 12) ?? 12,
      office_days: f.office === "daily" ? whole(f.days, 366) : null,
    });
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Räume zu Hause" className="mt-3 flex flex-col gap-4 border border-line p-3">
      <fieldset className="m-0 flex flex-col gap-3 border-0 p-0">
        <legend className="p-0 font-semibold">Werkstatt oder Lager</legend>
        <p className="m-0 text-[13px] text-muted">
          Ein Raum mit Maschinen oder Material, der kein Büro ist und fast nur betrieblich genutzt wird. Zählt mit seinem Anteil an den Kosten.
        </p>
        <div className="grid grid-cols-2 items-start gap-3">
          <Field label="Werkstatt (m²)" hint="Leer: keine Werkstatt">
            {(id) => <Input id={id} inputMode="decimal" value={f.workshop} onChange={(e) => set({ workshop: e.target.value })} />}
          </Field>
          <Field label="Monate Werkstatt">
            {(id) => <Input id={id} inputMode="numeric" value={f.workshopMonths} onChange={(e) => set({ workshopMonths: e.target.value })} />}
          </Field>
        </div>
      </fieldset>
      <fieldset className="m-0 flex flex-col gap-3 border-0 border-t border-line-soft p-0 pt-3">
        <legend className="float-left w-full p-0 font-semibold">Büro</legend>
        <Field label="Ansatz für das Büro" hint={OFFICE[f.office].hint}>
          {(id) => (
            <Select id={id} value={f.office} onChange={(e) => set({ office: e.target.value as Office })}>
              {(Object.keys(OFFICE) as Office[]).map((o) => (
                <option key={o} value={o}>
                  {OFFICE[o].label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="grid grid-cols-2 items-start gap-3 empty:hidden">
          {f.office === "costs" && (
            <Field label="Büro (m²)">
              {(id) => <Input id={id} inputMode="decimal" value={f.officeArea} onChange={(e) => set({ officeArea: e.target.value })} />}
            </Field>
          )}
          {(f.office === "costs" || f.office === "yearly") && (
            <Field label="Monate Büro">
              {(id) => <Input id={id} inputMode="numeric" value={f.officeMonths} onChange={(e) => set({ officeMonths: e.target.value })} />}
            </Field>
          )}
          {f.office === "daily" && (
            <Field label="Tage im Jahr">
              {(id) => <Input id={id} inputMode="numeric" value={f.days} onChange={(e) => set({ days: e.target.value })} />}
            </Field>
          )}
        </div>
      </fieldset>
      {needsCosts && (
        <fieldset className="m-0 flex flex-col gap-3 border-0 border-t border-line-soft p-0 pt-3">
          <legend className="float-left w-full p-0 font-semibold">Wohnung oder Haus</legend>
          <Field label="Gesamtfläche (m²)" hint="Alle Räume zusammen, auch Werkstatt und Büro. Liegt einer davon im Keller, den Keller mitzählen.">
            {(id) => <Input id={id} inputMode="decimal" value={f.total} onChange={(e) => set({ total: e.target.value })} />}
          </Field>
          <p className="m-0 text-[13px] text-muted">
            Kosten für das ganze Jahr. Zur Miete: Miete und Nebenkosten. Im Eigentum: Zinsen, Grundsteuer, Versicherung und so weiter. Ein
            eigener Raum kann Betriebsvermögen werden und ein späterer Verkauf dann Steuern kosten: vorher beraten lassen.
          </p>
          {costs.map((c, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-start gap-3">
              <Field label="Kosten">
                {(id) => (
                  <Input
                    id={id}
                    value={c.name}
                    maxLength={60}
                    onChange={(e) => setCosts((old) => old.map((x, n) => (n === i ? { ...x, name: e.target.value } : x)))}
                  />
                )}
              </Field>
              <Field label="Im Jahr (€)">
                {(id) => (
                  <Input
                    id={id}
                    inputMode="decimal"
                    value={c.amount}
                    onChange={(e) => setCosts((old) => old.map((x, n) => (n === i ? { ...x, amount: e.target.value } : x)))}
                  />
                )}
              </Field>
              <FieldAction>
                {costs.length > 1 && (
                  <IconButton label={`${c.name || "Kosten"} entfernen`} onClick={() => setCosts((old) => old.filter((_, n) => n !== i))}>
                    <Trash2 size={15} aria-hidden="true" />
                  </IconButton>
                )}
              </FieldAction>
            </div>
          ))}
          <div>
            <Button variant="ghost" disabled={costs.length >= 20} onClick={() => setCosts((old) => [...old, { name: "", amount: "" }])}>
              <Plus size={15} aria-hidden="true" /> Kosten
            </Button>
          </div>
        </fieldset>
      )}
      <ErrorBox message={message} />
      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <span className="mr-auto font-semibold" aria-live="polite">
          Werkstatt {formatMoney(workshop ?? 0)}, Büro {formatMoney(office ?? 0)}
        </span>
        {saved && (
          <Button variant="ghost" disabled={save.isPending} onClick={() => void send(null)}>
            Aus der EÜR entfernen
          </Button>
        )}
        <Button type="submit" variant="primary" disabled={save.isPending}>
          In die EÜR übernehmen
        </Button>
      </div>
    </form>
  );
}
