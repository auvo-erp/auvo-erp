import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, query } from "./http";

export type Company = {
  company_name: string | null;
  street: string | null;
  street2: string | null;
  postal_code: string | null;
  city: string | null;
  country: string;
  phone: string | null;
  fax: string | null;
  email: string | null;
  website: string | null;
  managers: string | null;
  tax_number: string | null;
  vat_id: string | null;
  register_court: string | null;
  register_number: string | null;
  bank_holder: string | null;
  bank_name: string | null;
  iban: string | null;
  bic: string | null;
  small_business: boolean;
  small_business_note: string | null;
  has_logo: boolean;
  default_small_business_note: string;
};

export type CompanyInput = Omit<Company, "has_logo" | "default_small_business_note">;

export type Variable = { name: string; description: string };

export type DocumentKind = {
  key: string;
  label: string;
  variables: Variable[];
  rows: Record<string, Variable[]>;
  images: Variable[];
  has_builtin_template: boolean;
};

export type TemplateCheck = {
  placeholders: string[];
  unknown: string[];
  blocks: Record<string, string[]>;
  unknown_blocks: string[];
  images: string[];
};

export type DocumentTemplate = {
  id: string;
  kind: string;
  name: string;
  notes: string | null;
  is_default: boolean;
  archived: boolean;
  filename: string;
  size: number;
  created_at: string;
  check: TemplateCheck;
};

const COMPANY_KEY = ["company"];
const TEMPLATES_KEY = ["document-templates"];

export function useCompany() {
  return useQuery({ queryKey: COMPANY_KEY, queryFn: () => http.get<Company>("/api/company") });
}

export function useSaveCompany() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CompanyInput) => http.put<Company>("/api/company", body),
    onSuccess: (c) => qc.setQueryData(COMPANY_KEY, c),
  });
}

/** Logo als Blob (für die Anzeige als Bild); null, wenn keins hinterlegt ist. */
export function useLogo(enabled: boolean, version: string) {
  return useQuery({
    queryKey: ["company-logo", version],
    queryFn: () => http.blob("/api/company/logo"),
    enabled,
  });
}

export function useUploadLogo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return http.upload<Company>("/api/company/logo", form, "PUT");
    },
    onSuccess: (c) => {
      qc.setQueryData(COMPANY_KEY, c);
      qc.invalidateQueries({ queryKey: ["company-logo"] });
    },
  });
}

export function useDeleteLogo() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => http.del<Company>("/api/company/logo"),
    onSuccess: (c) => qc.setQueryData(COMPANY_KEY, c),
  });
}

export function useDocumentKinds() {
  return useQuery({ queryKey: ["document-kinds"], queryFn: () => http.get<DocumentKind[]>("/api/document-kinds") });
}

export function useDocumentTemplates(archived: boolean) {
  return useQuery({
    queryKey: [...TEMPLATES_KEY, archived],
    queryFn: () => http.get<DocumentTemplate[]>(`/api/document-templates${query({ archived: archived || undefined })}`),
  });
}

export function useUploadTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, ...meta }: { file: File; kind: string; name: string; is_default: boolean }) => {
      const form = new FormData();
      form.append("data", JSON.stringify(meta));
      form.append("file", file);
      return http.upload<DocumentTemplate>("/api/document-templates", form);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: TEMPLATES_KEY }),
  });
}

export function useUpdateTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; is_default?: boolean; archived?: boolean; name?: string }) =>
      http.patch<DocumentTemplate>(`/api/document-templates/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: TEMPLATES_KEY }),
  });
}

export function usePreview() {
  return useMutation({
    mutationFn: ({ kind, templateId }: { kind: string; templateId?: string }) =>
      http.blob(
        `/api/document-kinds/${encodeURIComponent(kind)}/preview${query({ template_id: templateId })}`,
        "POST",
      ),
  });
}

export const templateFileUrl = (id: string) => `/api/document-templates/${id}/file`;
export const builtinTemplateUrl = (kind: string) =>
  `/api/document-kinds/${encodeURIComponent(kind)}/builtin-template`;
