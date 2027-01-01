import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";

import { http } from "./http";

/** Ansicht: hell, dunkel oder wie das Gerät (Standard). */
export type ThemeChoice = "system" | "light" | "dark";

const PREFERENCE = "ui.theme";
const QUERY_KEY = ["preferences", PREFERENCE];
/** Letzte Wahl in diesem Browser: gilt sofort beim Laden und auf den Anmeldeseiten. */
const STORAGE_KEY = "auvo.theme";

const isChoice = (v: unknown): v is ThemeChoice => v === "system" || v === "light" || v === "dark";

const lightQuery = () => window.matchMedia?.("(prefers-color-scheme: light)");

const listeners = new Set<() => void>();

function storedChoice(): ThemeChoice {
  const v = localStorage.getItem(STORAGE_KEY);
  return isChoice(v) ? v : "system";
}

function resolved(): "light" | "dark" {
  const choice = storedChoice();
  if (choice !== "system") return choice;
  return lightQuery()?.matches ? "light" : "dark";
}

function refresh() {
  document.documentElement.dataset.theme = resolved();
  for (const l of listeners) l();
}

function applyTheme(choice: ThemeChoice) {
  localStorage.setItem(STORAGE_KEY, choice);
  refresh();
}

/** Einmal beim Start: Ansicht setzen und Änderungen am Gerät folgen. */
export function initTheme() {
  refresh();
  lightQuery()?.addEventListener("change", refresh);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Gespeicherte Ansicht des Benutzers übernehmen; einmal im Rahmen der App (Layout). */
export function useSyncTheme() {
  const { data } = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => http.get<{ key: string; value: unknown }>(`/api/me/preferences/${PREFERENCE}`),
    staleTime: Infinity,
  });
  const value = data?.value;
  useEffect(() => {
    if (isChoice(value)) applyTheme(value);
  }, [value]);
}

/** Aktuelle Wahl, die daraus folgende Ansicht und Umschalten (wirkt sofort, je Benutzer gespeichert). */
export function useTheme() {
  const qc = useQueryClient();
  const choice = useSyncExternalStore(subscribe, storedChoice);
  const theme = useSyncExternalStore(subscribe, resolved);
  const save = useMutation({
    mutationFn: (value: ThemeChoice) => http.put(`/api/me/preferences/${PREFERENCE}`, { value }),
    onMutate: async (value) => {
      // eine noch laufende Abfrage darf die neue Wahl nicht überschreiben
      await qc.cancelQueries({ queryKey: QUERY_KEY });
      applyTheme(value);
      qc.setQueryData(QUERY_KEY, { key: PREFERENCE, value });
    },
    onError: () => void qc.invalidateQueries({ queryKey: QUERY_KEY }),
  });
  return { choice, theme, setTheme: save.mutate };
}
