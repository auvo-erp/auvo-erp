import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { BadgeTone } from "../components/feedback";
import { http } from "./http";

export type FlowDoc = {
  /** Belegart, z. B. "rechnungen.invoice" */
  kind: string;
  id: string;
  label: string;
  path: string;
  number: string | null;
  subtitle: string | null;
  day: string | null;
  amount: string | null;
  /** Betrag ist netto (Bestellungen) */
  net: boolean;
  status: string;
  tone: BadgeTone;
  hint: string | null;
};

export type FlowStep = {
  key: string;
  label: string;
  current: boolean;
  number: string | null;
  /** null: gibt es noch nicht */
  path: string | null;
  state: string | null;
  tone: BadgeTone;
  /** weitere Belege dieser Art */
  more: number;
  action: { label: string; path: string } | null;
};

export type DocumentFlow = {
  steps: FlowStep[];
  groups: { key: string; label: string; docs: FlowDoc[] }[];
  hints: { text: string; number: string | null; path: string }[];
};

export type OpenEnds = {
  groups: { key: string; label: string; total: number; can_hide: boolean; docs: FlowDoc[] }[];
  failed: string[];
  /** Zahl der ausgeblendeten Belege, auch inzwischen erledigter */
  hidden: number;
};

export type HiddenOpenEnd = {
  rule: string;
  label: string;
  can_restore: boolean;
  doc: FlowDoc;
  reason: string | null;
  hidden_by: string | null;
  hidden_at: string;
};

/** Belegfluss eines Belegs; nach jeder gespeicherten Änderung neu geladen (siehe `main.tsx`). */
export function useDocumentFlow(kind: string, id: string) {
  return useQuery({ queryKey: ["flow", kind, id], queryFn: () => http.get<DocumentFlow>(`/api/flow/${kind}/${id}`) });
}

export function useOpenEnds(since: string, limit: number) {
  return useQuery({
    queryKey: ["flow", "open-ends", since, limit],
    queryFn: () => http.get<OpenEnds>(`/api/flow/open-ends?since=${since}&limit=${limit}`),
  });
}

const HIDDEN = "/api/flow/open-ends/hidden";

export function useHiddenOpenEnds(enabled: boolean) {
  return useQuery({ queryKey: ["flow", "hidden"], queryFn: () => http.get<HiddenOpenEnd[]>(HIDDEN), enabled });
}

/** „Passt so“ und zurückholen (seit 0.78). */
export function useHideOpenEnd() {
  const client = useQueryClient();
  const onSuccess = () => client.invalidateQueries({ queryKey: ["flow"] });
  const hide = useMutation({
    mutationFn: (v: { rule: string; doc_id: string; reason: string | null }) => http.post<void>(HIDDEN, v),
    onSuccess,
  });
  const restore = useMutation({
    mutationFn: (v: { rule: string; doc_id: string }) => http.del(`${HIDDEN}/${v.rule}/${v.doc_id}`),
    onSuccess,
  });
  return { hide, restore };
}
