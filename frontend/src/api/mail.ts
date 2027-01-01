import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http, query } from "./http";

export type Security = "starttls" | "ssl";

export type MailAccount = {
  id: string;
  purpose: string;
  host: string;
  port: number;
  security: Security;
  username: string | null;
  has_password: boolean;
  from_name: string;
  from_address: string;
  reply_to: string | null;
  signature: string | null;
  is_active: boolean;
};

export type MailAccountInput = Omit<MailAccount, "id" | "has_password"> & { password?: string | null };

export type Purpose = { key: string; label: string };

export type MailTemplate = {
  key: string;
  label: string;
  description: string;
  purpose: string;
  kind: "internal" | "external";
  subject: string;
  body: string;
  customized: boolean;
  default_subject: string;
  default_body: string;
  variables: Record<string, string>;
};

export type MailStatus = "queued" | "sending" | "sent" | "failed" | "cancelled";

export type OutboxItem = {
  id: string;
  purpose: string;
  kind: "internal" | "external";
  category: string;
  status: MailStatus;
  from_address: string | null;
  to_addrs: string[];
  cc_addrs: string[];
  subject: string;
  template_key: string | null;
  party_id: string | null;
  user_id: string | null;
  created_at: string;
  send_after: string;
  attempts: number;
  last_error: string | null;
  sent_at: string | null;
};

export type OutboxDetail = OutboxItem & {
  bcc_addrs: string[];
  body_text: string;
  body_html: string | null;
  message_id: string | null;
};

export const STATUS_LABEL: Record<MailStatus, string> = {
  queued: "Wartet",
  sending: "Wird gesendet",
  sent: "Gesendet",
  failed: "Fehlgeschlagen",
  cancelled: "Abgebrochen",
};

export function usePurposes() {
  return useQuery({ queryKey: ["mail", "purposes"], queryFn: () => http.get<Purpose[]>("/api/mail/purposes") });
}

export function useMailAccounts() {
  return useQuery({ queryKey: ["mail", "accounts"], queryFn: () => http.get<MailAccount[]>("/api/mail/accounts") });
}

function useInvalidate(...key: string[]) {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["mail", ...key] });
}

export function useSaveMailAccount(id: string | null) {
  const invalidate = useInvalidate("accounts");
  return useMutation({
    mutationFn: (body: Partial<MailAccountInput>) =>
      id ? http.patch<MailAccount>(`/api/mail/accounts/${id}`, body) : http.post<MailAccount>("/api/mail/accounts", body),
    onSuccess: invalidate,
  });
}

export function useDeleteMailAccount() {
  const invalidate = useInvalidate("accounts");
  return useMutation({
    mutationFn: (id: string) => http.del<void>(`/api/mail/accounts/${id}`),
    onSuccess: invalidate,
  });
}

export function useTestMail(id: string) {
  return useMutation({ mutationFn: (to: string) => http.post<void>(`/api/mail/accounts/${id}/test`, { to }) });
}

export function useMailTemplates() {
  return useQuery({ queryKey: ["mail", "templates"], queryFn: () => http.get<MailTemplate[]>("/api/mail/templates") });
}

export function useSaveTemplate(key: string) {
  const invalidate = useInvalidate("templates");
  return useMutation({
    mutationFn: (body: { subject: string; body: string }) => http.put<MailTemplate>(`/api/mail/templates/${key}`, body),
    onSuccess: invalidate,
  });
}

export function useResetTemplate(key: string) {
  const invalidate = useInvalidate("templates");
  return useMutation({
    mutationFn: () => http.del<MailTemplate>(`/api/mail/templates/${key}`),
    onSuccess: invalidate,
  });
}

export function usePreviewTemplate(key: string) {
  return useMutation({
    mutationFn: (body: { subject: string; body: string }) =>
      http.post<{ subject: string; body: string; html: string }>(`/api/mail/templates/${key}/preview`, body),
  });
}

export type OutboxFilter = { status?: MailStatus; kind?: "internal" | "external"; q?: string; limit?: number; offset?: number };

export function useOutbox(filter: OutboxFilter) {
  return useQuery({
    queryKey: ["mail", "outbox", filter],
    queryFn: () =>
      http.get<{ items: OutboxItem[]; total: number; limit: number; offset: number }>(`/api/mail/outbox${query(filter)}`),
    placeholderData: keepPreviousData,
    // Status ändert sich durch den Worker im Hintergrund
    refetchInterval: 10_000,
  });
}

export function useOutboxMail(id: string | null) {
  return useQuery({
    queryKey: ["mail", "outbox", "detail", id],
    queryFn: () => http.get<OutboxDetail>(`/api/mail/outbox/${id}`),
    enabled: !!id,
  });
}

export function useOutboxAction() {
  const invalidate = useInvalidate("outbox");
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: "retry" | "cancel" }) =>
      http.post<OutboxDetail>(`/api/mail/outbox/${id}/${action}`),
    onSuccess: invalidate,
  });
}

export function usePasswordForgot() {
  return useMutation({
    mutationFn: (email: string) => http.post<{ detail: string }>("/api/auth/password-forgot", { email }),
  });
}

export type CustomerTemplate = {
  id: string;
  name: string;
  purpose: string;
  subject: string;
  body: string;
  archived_at: string | null;
};

export type CustomerTemplateInput = Pick<CustomerTemplate, "name" | "purpose" | "subject" | "body">;

export function useCustomerTemplates(archived: boolean) {
  return useQuery({
    queryKey: ["mail", "customer-templates", archived],
    queryFn: () => http.get<CustomerTemplate[]>(`/api/mail/customer-templates${query({ archived })}`),
  });
}

export function useCustomerVariables() {
  return useQuery({
    queryKey: ["mail", "customer-variables"],
    queryFn: () => http.get<Record<string, string>>("/api/mail/customer-templates/variables"),
    staleTime: Infinity,
  });
}

export function useSaveCustomerTemplate(id: string | null) {
  const invalidate = useInvalidate("customer-templates");
  return useMutation({
    mutationFn: (body: CustomerTemplateInput) =>
      id
        ? http.put<CustomerTemplate>(`/api/mail/customer-templates/${id}`, body)
        : http.post<CustomerTemplate>("/api/mail/customer-templates", body),
    onSuccess: invalidate,
  });
}

export function useArchiveCustomerTemplate() {
  const invalidate = useInvalidate("customer-templates");
  return useMutation({
    mutationFn: ({ id, restore }: { id: string; restore: boolean }) =>
      http.post<CustomerTemplate>(`/api/mail/customer-templates/${id}/archive${query({ restore })}`),
    onSuccess: invalidate,
  });
}

export function usePreviewCustomerTemplate() {
  return useMutation({
    mutationFn: (body: { subject: string; body: string }) =>
      http.post<{ subject: string; body: string; html: string }>("/api/mail/customer-templates/preview", body),
  });
}
