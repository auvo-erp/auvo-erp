import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http } from "./http";
import type { MailStatus } from "./mail";

export type PartyMailItem = {
  id: string;
  status: MailStatus;
  to_addrs: string[];
  cc_addrs: string[];
  subject: string;
  from_address: string | null;
  contact_id: string | null;
  created_at: string;
  sent_at: string | null;
  last_error: string | null;
  author: string | null;
  attachments: number;
};

export type PartyMailDetail = PartyMailItem & {
  bcc_addrs: string[];
  body_text: string;
  files: { id: string; filename: string; content_type: string; size: number }[];
};

export type MailOptions = {
  recipients: { email: string; label: string; contact_id: string | null }[];
  accounts: { purpose: string; label: string; from_address: string }[];
  templates: { id: string; name: string; purpose: string }[];
  my_email: string;
  max_attachments_mb: number;
};

export type PartyMailInput = {
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  purpose: string;
  contact_id: string | null;
  bcc_me: boolean;
};

const base = (partyId: string) => `/api/parties/${partyId}`;

export function usePartyMail(partyId: string, mailId: string | null) {
  return useQuery({
    queryKey: ["party-mails", partyId, mailId],
    queryFn: () => http.get<PartyMailDetail>(`${base(partyId)}/mails/${mailId}`),
    enabled: !!mailId,
  });
}

export function attachmentUrl(partyId: string, mailId: string, attachmentId: string) {
  return `${base(partyId)}/mails/${mailId}/attachments/${attachmentId}`;
}

export function useMailOptions(partyId: string) {
  return useQuery({
    queryKey: ["party-mail-options", partyId],
    queryFn: () => http.get<MailOptions>(`${base(partyId)}/mail-options`),
  });
}

export function useRenderTemplate(partyId: string) {
  return useMutation({
    mutationFn: (body: { template_id: string; contact_id: string | null }) =>
      http.post<{ subject: string; body: string; purpose: string }>(`${base(partyId)}/mails/render`, body),
  });
}

export function useSendPartyMail(partyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ data, files }: { data: PartyMailInput; files: File[] }) => {
      const form = new FormData();
      form.append("data", JSON.stringify(data));
      for (const f of files) form.append("files", f, f.name);
      return http.upload<PartyMailDetail>(`${base(partyId)}/mails`, form);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["correspondence", partyId] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}
