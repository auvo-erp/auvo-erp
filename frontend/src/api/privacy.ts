// Datenschutz: Anfragen, Auskunft, Löschung, gesperrte Kunden und Löschliste (/api/privacy, seit 0.70).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, query } from "./http";

export type RequestKind = "access" | "erasure" | "rectification" | "objection" | "other";

export const REQUEST_LABEL: Record<RequestKind, string> = {
  access: "Auskunft",
  erasure: "Löschung",
  rectification: "Berichtigung",
  objection: "Widerspruch",
  other: "Sonstiges",
};

export type PrivacyRequest = {
  id: string;
  kind: RequestKind;
  party_id: string | null;
  party_name: string | null;
  requester: string | null;
  received_on: string;
  due_on: string;
  note: string | null;
  done_on: string | null;
  result: string | null;
};

export type RequestInput = {
  kind: RequestKind;
  party_id: string | null;
  requester: string | null;
  received_on: string;
  note: string | null;
};

export type PrivacySettings = {
  recipients: string;
  authority: string;
  places: string[];
  document_years: number;
  letter_years: number;
  contact_years: number;
  register_notes: string | null;
  saved: boolean;
};

export type SettingsInput = Omit<PrivacySettings, "saved">;

export type CleanupKind = "locked" | "contact" | "documents";

export type Suggestion = {
  kind: CleanupKind;
  party_id: string;
  number: string;
  name: string;
  last_day: string | null;
  items: string[];
  fingerprint: string;
};

export type CleanupResult = { done: number; failed: { number: string; reason: string }[] };

export type AccessItem = {
  key: string;
  title: string;
  day: string | null;
  fields: Record<string, string>;
  content: string | null;
  files: string[];
};

export type Access = {
  party_id: string;
  number: string;
  name: string;
  locked_until: string | null;
  places: string[];
  settings_saved: boolean;
  sections: { label: string; items: AccessItem[] }[];
};

export type ErasurePreview = {
  number: string;
  name: string;
  result: "delete" | "lock";
  locked_until: string | null;
  has_offers: boolean;
  keep_offers: boolean;
  blockers: string[];
  places: string[];
  fingerprint: string;
  sections: {
    label: string;
    items: { title: string; day: string | null; keep: boolean; until: string | null; reason: string }[];
  }[];
};

export type ErasureKind = "deleted" | "locked" | "contact" | "documents";

export type Erasure = {
  id: string;
  kind: ErasureKind;
  party_id: string;
  contact_id: string | null;
  party_number: string;
  counts: Record<string, number>;
  places: Record<string, boolean>;
  created_at: string;
};

/** Was die Prüfung nach dem Einspielen einer Sicherung braucht. */
export type ErasureRef = Pick<Erasure, "kind" | "party_id" | "contact_id" | "party_number">;

export type LockedParty = {
  id: string;
  number: string;
  display_name: string;
  locked_at: string;
  locked_until: string | null;
};

const BASE = "/api/privacy";
const KEY = "privacy";
const party = (id: string) => `${BASE}/parties/${id}`;

function useList<T>(name: string) {
  return useQuery({ queryKey: [KEY, name], queryFn: () => http.get<T>(`${BASE}/${name}`) });
}

export const useRequests = () => useList<PrivacyRequest[]>("requests");
export const usePrivacySettings = () => useList<PrivacySettings>("settings");
export const useLocked = () => useList<LockedParty[]>("locked");
export const usePeriods = () => useList<{ label: string; text: string }[]>("periods");
export const useErasures = () => useList<Erasure[]>("erasures");

export function useAccess(partyId: string) {
  return useQuery({ queryKey: [KEY, "access", partyId], queryFn: () => http.get<Access>(`${party(partyId)}/access`) });
}

export function useErasurePreview(partyId: string, keepOffers: boolean) {
  return useQuery({
    queryKey: [KEY, "erasure", partyId, keepOffers],
    queryFn: () => http.get<ErasurePreview>(`${party(partyId)}/erasure${query({ keep_offers: keepOffers })}`),
    // Die Vorschau muss zum heutigen Stand passen, sonst lehnt der Server ab
    staleTime: 0,
  });
}

export function useCleanup(keepOffers: boolean) {
  return useQuery({
    queryKey: [KEY, "cleanup", keepOffers],
    queryFn: () => http.get<Suggestion[]>(`${BASE}/cleanup${query({ keep_offers: keepOffers })}`),
    staleTime: 0,
  });
}

/** Verarbeitungsverzeichnis: fertig als PDF oder zum Bearbeiten als ODT. */
export const registerFile = (format: "pdf" | "odt") => http.blob(`${BASE}/register/${format}`);

/** Schreiben als PDF oder alles zusammen als ZIP; `exclude` sind Schlüssel abgewählter Einträge. */
export function accessFile(partyId: string, format: "pdf" | "zip", exclude: string[]): Promise<Blob> {
  return http.blob(`${party(partyId)}/access/${format}`, "POST", { exclude });
}

export function checkErasures(erasures: ErasureRef[]): Promise<ErasureRef[]> {
  return http.post<ErasureRef[]>(`${BASE}/erasures/check`, { erasures });
}

/** Nach jeder Änderung hier können Kunden, Belege, Protokoll und Zahlen im Menü anders aussehen. */
function useChange<V, R>(mutationFn: (v: V) => Promise<R>, all = false) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: async () => {
      if (all) await qc.invalidateQueries();
      else {
        await qc.invalidateQueries({ queryKey: [KEY] });
        await qc.invalidateQueries({ queryKey: ["menuCounts"] });
      }
    },
  });
}

export const useCreateRequest = () =>
  useChange((body: RequestInput) => http.post<PrivacyRequest>(`${BASE}/requests`, body));

export const useUpdateRequest = () =>
  useChange(({ id, ...body }: { id: string; done?: boolean; due_on?: string; result?: string | null }) =>
    http.patch<PrivacyRequest>(`${BASE}/requests/${id}`, body),
  );

export const useDeleteRequest = () => useChange((id: string) => http.del(`${BASE}/requests/${id}`));

export const useSaveSettings = () =>
  useChange((body: SettingsInput) => http.put<PrivacySettings>(`${BASE}/settings`, body));

export const useUpdatePlaces = () =>
  useChange(({ id, places }: { id: string; places: Record<string, boolean> }) =>
    http.patch<Erasure>(`${BASE}/erasures/${id}`, { places }),
  );

export const useUnlock = () => useChange((id: string) => http.post<void>(`${party(id)}/unlock`), true);

export const useRunCleanup = () =>
  useChange(
    (body: { keep_offers: boolean; items: Pick<Suggestion, "kind" | "party_id" | "fingerprint">[] }) =>
      http.post<CleanupResult>(`${BASE}/cleanup`, body),
    true,
  );

/** Werbesperre nach einem Widerspruch. */
export const useBlockMarketing = () =>
  useChange((id: string) => http.patch(`/api/parties/${id}`, { no_marketing: true }), true);

/** Ohne Neuladen: Den Kunden gibt es danach vielleicht nicht mehr, die Seite wechselt selbst. */
export function useErase(partyId: string) {
  return useMutation({
    mutationFn: (body: { keep_offers: boolean; fingerprint: string; number: string }) =>
      http.post<Erasure>(`${party(partyId)}/erasure`, body),
  });
}

export const useEraseContact = (partyId: string) =>
  useChange((id: string) => http.post<Erasure>(`${party(partyId)}/contacts/${id}/erasure`), true);

export function contactPreview(partyId: string, id: string) {
  return http.get<{ name: string; party_name: string; mails: number; places: string[] }>(
    `${party(partyId)}/contacts/${id}/erasure`,
  );
}

/** Aufgabe im Modul Aufgaben, wenn es eingeschaltet ist. */
export const useCreateTask = () =>
  useMutation({
    mutationFn: (body: { title: string; due: string; party_id: string | null }) => http.post("/api/aufgaben/tasks", body),
  });
