// Laufende Uhr: Anzeige im Sekundentakt, Starten und Anhalten mit Rückfrage nach über 10 Stunden.
import { useEffect, useState } from "react";

import { ApiError, useDialog } from "@auvo/core";

import { type StartInput, useDeleteEntry, useStart, useStop, useTimer } from "./api";
import { clock, parseDuration } from "./time";

const FORGOTTEN = 10 * 3600 * 1000;

/** Millisekunden seit dem Start, jede Sekunde neu; 0 ohne laufende Uhr. */
export function useElapsed(): number {
  const timer = useTimer().data;
  const startedAt = timer?.entry?.started_at;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!startedAt) return;
    setNow(Date.now());
    const handle = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(handle);
  }, [startedAt]);
  return startedAt && timer ? Math.max(0, now + timer.offset - new Date(startedAt).getTime()) : 0;
}

export function useTimerActions() {
  const timer = useTimer().data;
  const dialog = useDialog();
  const startTimer = useStart();
  const stopTimer = useStop();
  const discard = useDeleteEntry();

  /** Dauer für eine vergessene Uhr; false: abgebrochen, null: gemessene Zeit nehmen */
  async function askDuration(): Promise<number | null | false> {
    const entry = timer?.entry;
    if (!entry?.started_at) return null;
    const elapsed = Date.now() + timer!.offset - new Date(entry.started_at).getTime();
    if (elapsed <= FORGOTTEN) return null;
    let message = `Die Uhr „${entry.activity}“ läuft seit ${clock(elapsed)} Stunden. Wie lange hast du wirklich gearbeitet?`;
    for (;;) {
      const text = await dialog.prompt({ title: "Uhr vergessen?", message, label: "Dauer, z. B. 1:30", confirmLabel: "Speichern" });
      if (text === null) return false;
      const minutes = parseDuration(text);
      if (minutes !== null) return minutes;
      message = "Bitte so eingeben: 1:30, 1,5 oder 90 min (höchstens 24 Stunden).";
    }
  }

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    try {
      await action();
      return true;
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      await dialog.alert({ title: "Das hat nicht geklappt", message: err.message });
      return false;
    }
  }

  async function stop(): Promise<boolean> {
    const minutes = await askDuration();
    if (minutes === false) return false;
    return run(() => stopTimer.mutateAsync(minutes));
  }

  /** Neue Uhr; eine laufende hält der Server an, eine vergessene fragt vorher nach der Dauer. */
  async function start(body: StartInput): Promise<boolean> {
    const minutes = await askDuration();
    if (minutes === false) return false;
    if (minutes !== null && !(await run(() => stopTimer.mutateAsync(minutes)))) return false;
    return run(() => startTimer.mutateAsync(body));
  }

  async function drop(): Promise<void> {
    const entry = timer?.entry;
    if (!entry) return;
    const sure = await dialog.confirm({
      title: "Laufende Uhr verwerfen?",
      message: "Die Zeit wird nicht gespeichert.",
      confirmLabel: "Verwerfen",
      danger: true,
    });
    if (sure) await run(() => discard.mutateAsync(entry.id));
  }

  return { entry: timer?.entry ?? null, start, stop, drop, busy: startTimer.isPending || stopTimer.isPending || discard.isPending };
}
