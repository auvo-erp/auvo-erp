import { type FormEvent, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatMoney,
  Input,
  PartyPicker,
  useCan,
  useDialog,
} from "@auvo/core";

import { drivenKm, formatKm, kmInput, kmOf, type Place, RATE, today, type Trip, useSaveTrip } from "./api";

type Form = {
  day: string;
  destination: string;
  purpose: string;
  distance: string;
  round_trip: boolean;
  party: { id: string; display_name: string } | null;
};

const partyOf = (x: { party_id: string | null; party_name: string | null }) =>
  x.party_id ? { id: x.party_id, display_name: x.party_name ?? "" } : null;

const toForm = (t?: Trip): Form => ({
  day: t?.day ?? today(),
  destination: t?.destination ?? "",
  purpose: t?.purpose ?? "",
  distance: kmInput(t?.distance),
  round_trip: t?.round_trip ?? true,
  party: t ? partyOf(t) : null,
});

/** Fahrt eintragen oder ändern; bekannte Ziele füllen Zweck, Kilometer und Kunde aus. */
export function TripForm({ trip, places, onDone }: { trip?: Trip; places: Place[]; onDone?: () => void }) {
  const [f, setF] = useState<Form>(() => toForm(trip));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const save = useSaveTrip();
  const dialog = useDialog();
  const canParties = useCan("parties.read");
  const km = drivenKm(f.distance, f.round_trip);

  function set(changes: Partial<Form>) {
    setF((old) => ({ ...old, ...changes }));
    setDone(null);
  }

  function take(p: Place) {
    set({
      destination: p.destination,
      purpose: p.purpose,
      distance: kmInput(p.distance),
      round_trip: p.round_trip,
      party: partyOf(p),
    });
    setErrors({});
  }

  /** Bekanntes Ziel getippt oder aus der Liste gewählt: leere Felder ergänzen. */
  function setDestination(destination: string) {
    const known = places.find((p) => p.destination.toLowerCase() === destination.trim().toLowerCase());
    if (known && !f.distance && !f.purpose) take({ ...known, destination });
    else set({ destination });
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    setDone(null);
    const distance = kmOf(f.distance);
    const found: Record<string, string> = {};
    if (!f.day) found.day = "Datum fehlt";
    if (!f.destination.trim()) found.destination = "Ziel fehlt";
    if (!f.purpose.trim()) found.purpose = "Zweck fehlt";
    if (!distance) found.distance = "Kilometer angeben, z. B. 12,5";
    setErrors(found);
    if (Object.keys(found).length || !distance) return;
    const body = {
      day: f.day,
      destination: f.destination.trim(),
      purpose: f.purpose.trim(),
      distance,
      round_trip: f.round_trip,
      party_id: f.party?.id ?? null,
    };
    async function send(confirm: boolean): Promise<Trip | null> {
      try {
        return await save.mutateAsync({ id: trip?.id, body, confirm });
      } catch (err) {
        if (!(err instanceof ApiError) || err.status !== 409 || confirm) throw err;
        const ok = await dialog.confirm({ title: "Jahr ist abgeschlossen", message: err.message, confirmLabel: "Trotzdem speichern" });
        return ok ? send(true) : null;
      }
    }
    try {
      const saved = await send(false);
      if (!saved) return;
      if (onDone) return onDone();
      setDone(`Gespeichert: ${saved.destination}, ${formatKm(saved.km)}, ${formatMoney(saved.amount)}.`);
      // beim Nachtragen bleibt das Datum stehen
      setF({ ...toForm(), day: f.day });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <Card>
      <CardTitle title={trip ? "Fahrt ändern" : "Neue Fahrt"} sub="Betriebliche Fahrt mit dem privaten Auto" />
      <div aria-live="polite" className="empty:hidden">
        {done && <p className="mt-3 mb-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">{done}</p>}
      </div>
      {!trip && places.length > 0 && (
        <div className="mt-3 flex flex-col gap-1.5">
          <span className="text-[12.5px] font-semibold text-muted">Häufige Ziele</span>
          <div className="flex flex-wrap gap-2">
            {places.slice(0, 6).map((p) => (
              <Button key={p.destination} variant="ghost" className="max-w-full" onClick={() => take(p)}>
                <span className="truncate">{p.destination}</span>
              </Button>
            ))}
          </div>
        </div>
      )}
      <form onSubmit={submit} noValidate aria-label={trip ? "Fahrt ändern" : "Neue Fahrt"} className="mt-3 flex flex-col gap-3.5">
        <Field label="Datum" error={errors.day}>
          {(id) => <Input id={id} type="date" max={today()} value={f.day} onChange={(e) => set({ day: e.target.value })} />}
        </Field>
        <Field label="Ziel" hint="Ort oder Adresse, z. B. „Musterstraße 1, Beispielstadt“" error={errors.destination}>
          {(id) => (
            <>
              <Input
                id={id}
                list={`${id}-known`}
                autoComplete="off"
                maxLength={200}
                value={f.destination}
                onChange={(e) => setDestination(e.target.value)}
              />
              <datalist id={`${id}-known`}>
                {places.map((p) => (
                  <option key={p.destination} value={p.destination} />
                ))}
              </datalist>
            </>
          )}
        </Field>
        <Field label="Zweck" hint="z. B. „Auslieferung“ oder „Montage“" error={errors.purpose}>
          {(id) => <Input id={id} maxLength={300} value={f.purpose} onChange={(e) => set({ purpose: e.target.value })} />}
        </Field>
        <div className="flex flex-col gap-2">
          <Field label={f.round_trip ? "Kilometer (einfache Strecke)" : "Kilometer (ganze Fahrt)"} error={errors.distance}>
            {(id) => (
              <Input id={id} inputMode="decimal" placeholder="0" value={f.distance} onChange={(e) => set({ distance: e.target.value })} />
            )}
          </Field>
          <Checkbox label="Hin und zurück" checked={f.round_trip} onChange={(e) => set({ round_trip: e.target.checked })} />
          {km > 0 && (
            <span className="font-semibold tabular-nums">
              {formatKm(km)} gefahren = {formatMoney((km * RATE).toFixed(2))}
            </span>
          )}
        </div>
        {canParties && (
          <PartyPicker
            label="Kunde oder Lieferant"
            hint="freiwillig"
            value={f.party}
            error={errors.party_id}
            onChange={(p) =>
              set({
                party: p,
                ...(p && !f.destination ? { destination: [p.display_name, p.city].filter(Boolean).join(", ") } : {}),
              })
            }
          />
        )}
        <ErrorBox message={message} />
        <div className="flex gap-2">
          <Button type="submit" variant="primary" className="flex-1 py-3" disabled={save.isPending}>
            {save.isPending ? "Speichert …" : "Speichern"}
          </Button>
          {onDone && (
            <Button variant="ghost" onClick={onDone}>
              Abbrechen
            </Button>
          )}
        </div>
      </form>
    </Card>
  );
}
