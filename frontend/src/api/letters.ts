// Briefe an Kunden aus der Kundenakte und Briefvorlagen (/api/parties/{id}/letters, /api/letter-templates).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, query } from "./http";

export type Letter = {
  id: string;
  party_id: string;
  contact_id: string | null;
  contact_name: string | null;
  letter_date: string;
  subject: string;
  body: string;
  filename: string;
  size: number;
  author: string | null;
  created_at: string;
};

export type LetterInput = {
  contact_id: string | null;
  letter_date: string;
  subject: string;
  body: string;
};

export type LetterTemplate = {
  id: string;
  name: string;
  subject: string;
  body: string;
  archived_at: string | null;
};

export type LetterTemplateInput = Pick<LetterTemplate, "name" | "subject" | "body">;

const base = (partyId: string) => `/api/parties/${partyId}/letters`;

export function useLetters(partyId: string) {
  return useQuery({ queryKey: ["letters", partyId], queryFn: () => http.get<Letter[]>(base(partyId)) });
}

export function useCreateLetter(partyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: LetterInput) => http.post<Letter>(base(partyId), body),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["letters", partyId] });
      await qc.invalidateQueries({ queryKey: ["correspondence", partyId] });
      await qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}

/** Vorschau als PDF (wird nicht abgelegt). */
export function previewLetter(partyId: string, body: LetterInput): Promise<Blob> {
  return http.blob(`${base(partyId)}/preview`, "POST", body);
}

/** Abgelegter Brief als PDF. */
export function letterPdf(partyId: string, letterId: string): Promise<Blob> {
  return http.blob(`${base(partyId)}/${letterId}/pdf`);
}

export function useRenderLetterTemplate(partyId: string) {
  return useMutation({
    mutationFn: (body: { template_id: string; contact_id: string | null }) =>
      http.post<{ subject: string; body: string }>(`${base(partyId)}/render`, body),
  });
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Heutiges Datum als JJJJ-MM-TT in Ortszeit. */
export function today(now = new Date()): string {
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

// ---------- Vorlagen ----------

export function useLetterTemplates(archived = false, enabled = true) {
  return useQuery({
    queryKey: ["letter-templates", archived],
    queryFn: () => http.get<LetterTemplate[]>(`/api/letter-templates${query({ archived })}`),
    enabled,
  });
}

export function useLetterVariables() {
  return useQuery({
    queryKey: ["letter-templates", "variables"],
    queryFn: () => http.get<Record<string, string>>("/api/letter-templates/variables"),
  });
}

function useInvalidateTemplates() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["letter-templates"] });
}

export function useSaveLetterTemplate(id: string | null) {
  const invalidate = useInvalidateTemplates();
  return useMutation({
    mutationFn: (body: LetterTemplateInput) =>
      id ? http.put<LetterTemplate>(`/api/letter-templates/${id}`, body) : http.post<LetterTemplate>("/api/letter-templates", body),
    onSuccess: invalidate,
  });
}

export function useArchiveLetterTemplate() {
  const invalidate = useInvalidateTemplates();
  return useMutation({
    mutationFn: ({ id, restore }: { id: string; restore: boolean }) =>
      http.post<LetterTemplate>(`/api/letter-templates/${id}/archive${query({ restore })}`),
    onSuccess: invalidate,
  });
}

export function usePreviewLetterTemplate() {
  return useMutation({
    mutationFn: (body: { subject: string; body: string }) =>
      http.post<{ subject: string; body: string }>("/api/letter-templates/preview", body),
  });
}
