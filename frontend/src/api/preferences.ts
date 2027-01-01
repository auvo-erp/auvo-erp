import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http } from "./http";

/** Persönliche Einstellung des Benutzers im Mandanten (nur bekannte Schlüssel, siehe Backend). */
type Preference<T> = { key: string; value: T };

const prefKey = (key: string) => ["preferences", key];

/** Angeheftete Seiten der Sidebar (Pfade, in dieser Reihenfolge). */
export const FAVORITES = "nav.favorites";

/** Favoriten; fehlt der Wert oder hat er eine unerwartete Form, gilt eine leere Liste. */
export function useFavorites(): string[] {
  const q = useQuery({
    queryKey: prefKey(FAVORITES),
    queryFn: () => http.get<Preference<string[]>>(`/api/me/preferences/${FAVORITES}`),
    staleTime: Infinity,
  });
  const value = q.data?.value;
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** Favoriten speichern; die Sidebar zeigt die Änderung sofort, bei Fehler wird neu geladen. */
export function useSaveFavorites() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (paths: string[]) =>
      http.put<Preference<string[]>>(`/api/me/preferences/${FAVORITES}`, { value: paths }),
    onMutate: (paths) => {
      qc.setQueryData<Preference<string[]>>(prefKey(FAVORITES), { key: FAVORITES, value: paths });
    },
    onError: () => void qc.invalidateQueries({ queryKey: prefKey(FAVORITES) }),
  });
}

/** Pfad an- oder abheften; mehr als 20 Favoriten (Grenze im Backend) kommen nicht dazu. */
export function toggleFavorite(list: string[], path: string): string[] {
  if (list.includes(path)) return list.filter((p) => p !== path);
  return list.length >= 20 ? list : [...list, path];
}
