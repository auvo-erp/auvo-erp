import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http } from "./http";

export type UserItem = {
  id: string;
  email: string;
  display_name: string;
  active: boolean;
  activated: boolean;
  locked: boolean;
  mfa_enabled: boolean;
  last_login_at: string | null;
  created_at: string;
  /** Bestehendes Konto eingeladen, Einladung noch nicht angenommen */
  pending: boolean;
  invite_expires_at: string | null;
};

export type UserDetail = UserItem & {
  /** Passwort, E-Mail und Zwei-Faktor änderbar (Konto nicht auch in fremden Mandanten) */
  may_manage_account: boolean;
  /** Rechte des Benutzers, die man selbst nicht hat */
  foreign_permissions: string[];
};

export type Link = {
  path: string;
  purpose: "activation" | "password_reset";
  expires_at: string;
  /** Link wurde zusätzlich per Mail gesendet */
  mail_queued: boolean;
};

export function useUsers() {
  return useQuery({ queryKey: ["users"], queryFn: () => http.get<UserItem[]>("/api/users") });
}

export function useUser(id: string) {
  return useQuery({ queryKey: ["user", id], queryFn: () => http.get<UserDetail>(`/api/users/${id}`) });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["users"] });
    qc.invalidateQueries({ queryKey: ["user"] });
  };
}

export function useInviteUser() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { email: string; display_name: string }) =>
      http.post<{ user: UserItem; link: Link | null; mail_queued: boolean; pending: boolean }>("/api/users", body),
    onSuccess: invalidate,
  });
}

export function useUpdateUser(id: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: Partial<{ email: string; display_name: string; active: boolean }>) =>
      http.patch<UserDetail>(`/api/users/${id}`, body),
    onSuccess: invalidate,
  });
}

export function useNewLink(id: string) {
  return useMutation({
    mutationFn: (sendMail: boolean) => http.post<Link>(`/api/users/${id}/link`, { send_mail: sendMail }),
  });
}

export function useRevokeSessions(id: string) {
  return useMutation({ mutationFn: () => http.post<void>(`/api/users/${id}/revoke-sessions`) });
}

export function useResetMfa(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => http.post<void>(`/api/users/${id}/reset-mfa`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      qc.invalidateQueries({ queryKey: ["user"] });
    },
  });
}

export function useWithdrawInvitation(id: string) {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: () => http.del(`/api/users/${id}/invitation`), onSuccess: invalidate });
}
