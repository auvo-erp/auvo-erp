// Datenzugriff für das Modul Posteingang (/api/posteingang) — immer nur das eigene Postfach.
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export type Mailbox = {
  id: string;
  parent_id: string | null;
  name: string;
  role: string;
  unread: number;
};

export type Account = {
  configured: boolean;
  email_address: string | null;
  username: string | null;
  protocol: string;
  connected_protocol: string | null;
  host: string | null;
  imap_port: number;
  smtp_port: number;
  jmap_url: string | null;
  has_password: boolean;
  signature: string | null;
  enabled: boolean;
  last_sync_at: string | null;
  last_error: string | null;
};

export type Attachment = {
  id: string;
  filename: string;
  content_type: string;
  size: number;
  is_inline: boolean;
  cid: string | null;
};

export type MessageItem = {
  id: string;
  mailbox_id: string | null;
  mailbox_name: string | null;
  mailbox_role: string | null;
  sender_addr: string | null;
  sender_name: string | null;
  subject: string | null;
  received_at: string | null;
  seen: boolean;
  flagged: boolean;
  answered: boolean;
  status: string;
  party_id: string | null;
  party_name: string | null;
  contact_id: string | null;
  suggestion_party_id: string | null;
  suggestion_party_name: string | null;
  attachments: number;
};

export type MessageDetail = MessageItem & {
  to_addrs: string[];
  cc_addrs: string[];
  bcc_addrs: string[];
  body_text: string;
  body_html: string | null;
  size: number;
  files: Attachment[];
  forward_address: string | null;
  my_email: string | null;
};

export type MessageList = { items: MessageItem[]; total: number; unread: number };

export function useAccount() {
  return useQuery({ queryKey: ["posteingang", "account"], queryFn: () => http.get<Account>("/api/posteingang/account") });
}

export function useMailboxes() {
  return useQuery({ queryKey: ["posteingang", "mailboxes"], queryFn: () => http.get<Mailbox[]>("/api/posteingang/mailboxes") });
}

export function useMessages(params: { mailbox?: string; status?: string; q?: string; party?: string; offset: number }) {
  const qs = query({
    mailbox_id: params.mailbox,
    status: params.status,
    q: params.q,
    party_id: params.party,
    page: Math.floor(params.offset / 50) + 1,
    page_size: 50,
  });
  return useQuery({
    queryKey: ["posteingang", "messages", params],
    queryFn: () => http.get<MessageList>(`/api/posteingang/messages${qs}`),
  });
}

export function useMessage(id: string | undefined) {
  return useQuery({
    queryKey: ["posteingang", "message", id],
    queryFn: () => http.get<MessageDetail>(`/api/posteingang/messages/${id}`),
    enabled: !!id,
  });
}

export function useStats() {
  return useQuery({
    queryKey: ["posteingang", "stats"],
    queryFn: () => http.get<{ unread: number }>("/api/posteingang/stats"),
  });
}

export function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["posteingang"] });
}

export function useSaveAccount() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => http.put<Account>("/api/posteingang/account", body),
    onSuccess: invalidate,
  });
}

export function useTestAccount() {
  return useMutation({
    mutationFn: () => http.post<{ ok: boolean; protocol: string; mailboxes: number }>("/api/posteingang/account/test"),
  });
}

export function useFetchAccount() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: () => http.post<{ unread: number }>("/api/posteingang/account/fetch"),
    onSuccess: invalidate,
  });
}

export function usePatchFlags() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; seen?: boolean; flagged?: boolean; status?: string }) =>
      http.patch<MessageDetail>(`/api/posteingang/messages/${v.id}/flags`, {
        seen: v.seen,
        flagged: v.flagged,
        status: v.status,
      }),
    onSuccess: invalidate,
  });
}

export function useAssignParty() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; party_id: string | null; contact_id?: string | null; accept_suggestion?: boolean }) =>
      http.patch<MessageDetail>(`/api/posteingang/messages/${v.id}/party`, v),
    onSuccess: invalidate,
  });
}

export function useCreateMailbox() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { name: string; parent_id: string | null }) =>
      http.post<Mailbox>("/api/posteingang/mailboxes", v),
    onSuccess: invalidate,
  });
}

export function useRenameMailbox() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; name: string }) =>
      http.patch<Mailbox>(`/api/posteingang/mailboxes/${v.id}`, { name: v.name }),
    onSuccess: invalidate,
  });
}

export function useDeleteMailbox() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => http.del(`/api/posteingang/mailboxes/${id}`),
    onSuccess: invalidate,
  });
}

export function useEmptyMailbox() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => http.post<{ deleted: number }>(`/api/posteingang/mailboxes/${id}/empty`),
    onSuccess: invalidate,
  });
}

export function useMoveMessage() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; mailbox_id: string }) =>
      http.post<MessageDetail>(`/api/posteingang/messages/${v.id}/move`, { mailbox_id: v.mailbox_id }),
    onSuccess: invalidate,
  });
}

export function useMarkSpam() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => http.post<MessageDetail>(`/api/posteingang/messages/${id}/spam`),
    onSuccess: invalidate,
  });
}

export function useDeleteMessage() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => http.post(`/api/posteingang/messages/${id}/delete`),
    onSuccess: invalidate,
  });
}

export type ComposeData = {
  action: "send" | "draft";
  kind: "new" | "reply" | "forward";
  original_id: string | null;
  draft_id: string | null;
  party_id: string | null;
  to: string[];
  cc: string[];
  bcc: string[];
  subject: string;
  body: string;
  attachment_ids: string[];
  documents: { kind: string; id: string }[];
};

/** Mail senden oder als Entwurf speichern. */
export function useCompose() {
  const qc = useQueryClient();
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ data, files }: { data: ComposeData; files: File[] }) => {
      const form = new FormData();
      form.append("data", JSON.stringify(data));
      for (const f of files) form.append("files", f, f.name);
      return http.upload<{ id: string | null }>("/api/posteingang/compose", form);
    },
    onSuccess: () => {
      invalidate();
      void qc.invalidateQueries({ queryKey: ["correspondence"] });
    },
  });
}

export type PartyDocument = {
  kind: string;
  id: string;
  label: string;
  number: string | null;
  subtitle: string | null;
  day: string | null;
  path: string | null;
  filename: string | null;
  size: number | null;
};

/** Belege und Briefe eines Kunden (Kern), zum Anhängen und Ablegen. */
export function usePartyDocuments(partyId: string | null) {
  return useQuery({
    queryKey: ["posteingang", "documents", partyId],
    queryFn: () => http.get<PartyDocument[]>(`/api/parties/${partyId}/documents`),
    enabled: !!partyId,
  });
}

/** Textvorlagen für Kundenmails (Kern, System → E-Mail). */
export function useTemplates(partyId: string | null) {
  return useQuery({
    queryKey: ["party-mail-options", partyId],
    queryFn: () => http.get<{ templates: { id: string; name: string }[] }>(`/api/parties/${partyId}/mail-options`),
    enabled: !!partyId,
  });
}

export function useRenderTemplate() {
  return useMutation({
    mutationFn: (v: { partyId: string; templateId: string }) =>
      http.post<{ subject: string; body: string }>(`/api/parties/${v.partyId}/mails/render`, { template_id: v.templateId }),
  });
}

export type ThreadItem = {
  id: string;
  at: string | null;
  direction: "in" | "out";
  who: string;
  subject: string;
  text: string;
  path: string | null;
  current: boolean;
};

export function useThread(id: string) {
  return useQuery({
    queryKey: ["posteingang", "thread", id],
    queryFn: () => http.get<ThreadItem[]>(`/api/posteingang/messages/${id}/thread`),
  });
}

export type MessageLink = { kind: string; id: string; label: string; number: string | null; subtitle: string | null; path: string };

export function useMessageLinks(id: string | undefined) {
  return useQuery({
    queryKey: ["posteingang", "links", id],
    queryFn: () => http.get<MessageLink[]>(`/api/posteingang/messages/${id}/links`),
    enabled: !!id,
  });
}

export function useSetLink(messageId: string) {
  const invalidate = useInvalidate();
  const url = `/api/posteingang/messages/${messageId}/links`;
  return useMutation({
    mutationFn: (v: { kind: string; id: string; on: boolean }) =>
      v.on ? http.put<MessageLink[]>(url, { kind: v.kind, id: v.id }) : http.del<MessageLink[]>(`${url}/${v.kind}/${v.id}`),
    onSuccess: invalidate,
  });
}

export function useLinkedMessages(kind: string, id: string) {
  return useQuery({
    queryKey: ["posteingang", "linked", kind, id],
    queryFn: () => http.get<MessageItem[]>(`/api/posteingang/linked/${kind}/${id}`),
  });
}

/** URL zum Herunterladen (Anhang oder Rohmail). */
export function downloadUrl(messageId: string, attachmentId?: string) {
  return attachmentId
    ? `/api/posteingang/messages/${messageId}/attachments/${attachmentId}`
    : `/api/posteingang/messages/${messageId}/raw`;
}
