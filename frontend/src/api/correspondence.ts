// Schriftverkehr eines Kunden: Briefe und Mails in beide Richtungen (/api/parties/{id}/correspondence).
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { http, query } from "./http";

export type CorrespondenceItem = {
  /** letter, mail (Postausgang) oder `<modul>.<name>` */
  kind: string;
  id: string;
  at: string;
  direction: "in" | "out";
  title: string;
  who: string | null;
  path: string | null;
  status: string | null;
  error: string | null;
  attachments: number;
};

export function useCorrespondence(partyId: string, q: string, limit: number) {
  return useQuery({
    queryKey: ["correspondence", partyId, q, limit],
    queryFn: () =>
      http.get<{ items: CorrespondenceItem[]; more: boolean }>(`/api/parties/${partyId}/correspondence${query({ q, limit })}`),
    placeholderData: keepPreviousData,
    // Status ändert der Worker im Hintergrund
    refetchInterval: (s) =>
      s.state.data?.items.some((m) => m.status === "queued" || m.status === "sending") ? 5000 : false,
  });
}
