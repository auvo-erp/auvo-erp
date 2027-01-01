import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, http } from "./http";

export type TenantInfo = { id: string; name: string; slug: string };

export type MfaState = "ok" | "pending" | "setup";

export type Me = {
  user: { id: string; email: string; display_name: string };
  tenant: TenantInfo;
  tenants: TenantInfo[];
  permissions: string[];
  mfa: { state: MfaState; enabled: boolean; required: boolean; recovery_codes_left: number };
  /** im Mandanten aktive Module */
  modules: string[];
};

export type LoginResult = { status: "ok" | "mfa_required" | "mfa_setup_required"; me: Me | null };

export const ME_KEY = ["me"];

/** Angemeldeter Benutzer; null = nicht angemeldet. */
export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async () => {
      try {
        return await http.get<Me>("/api/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    retry: false,
    staleTime: 5 * 60_000,
  });
}

/** Passt ein vergebenes Recht oder Muster? Wie `matches()` in `access/registry.py`:
 * „*“ alles, „bereich.*“ bzw. „bereich.teil.*“ alles darunter, „*.read“ alle Leserechte. */
export function grants(grant: string, permission: string): boolean {
  if (grant === "*" || grant === permission) return true;
  if (grant.endsWith(".*")) return permission.startsWith(grant.slice(0, -1));
  if (grant.startsWith("*.")) return permission.endsWith(grant.slice(1));
  return false;
}

/** Darf der Benutzer das? Die API liefert die vergebenen Rechte samt Mustern. */
export function can(me: Me | null | undefined, permission: string): boolean {
  if (!me) return false;
  return me.permissions.some((g) => grants(g, permission));
}

export function useCan(permission: string): boolean {
  return can(useMe().data, permission);
}

/** Nach Anmeldung, Abmeldung oder Mandantenwechsel alle Serverdaten verwerfen. */
function useResetWith() {
  const qc = useQueryClient();
  return (me: Me | null) => {
    qc.clear();
    qc.setQueryData(ME_KEY, me);
  };
}

export function useLogin() {
  const reset = useResetWith();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; password: string; remember: boolean }) =>
      http.post<LoginResult>("/api/auth/login", body),
    onSuccess: async (r) => {
      if (r.me) reset(r.me);
      else {
        // Zweiter Faktor fehlt noch: Zustand vom Server holen
        qc.clear();
        await qc.fetchQuery({ queryKey: ME_KEY, queryFn: () => http.get<Me>("/api/auth/me") });
      }
    },
  });
}

export function useVerifyMfa() {
  const reset = useResetWith();
  return useMutation({
    mutationFn: (code: string) => http.post<Me>("/api/auth/mfa/verify", { code }),
    onSuccess: (me) => reset(me),
  });
}

export type MfaSetup = { secret: string; uri: string; qr_svg: string };

export function useMfaSetup() {
  return useMutation({ mutationFn: () => http.post<MfaSetup>("/api/auth/mfa/setup") });
}

function useRefreshMe() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ME_KEY });
}

export function useMfaConfirm() {
  return useMutation({
    mutationFn: (code: string) => http.post<{ codes: string[] }>("/api/auth/mfa/confirm", { code }),
  });
}

export function useNewRecoveryCodes() {
  const refresh = useRefreshMe();
  return useMutation({
    mutationFn: (code: string) => http.post<{ codes: string[] }>("/api/auth/mfa/recovery-codes", { code }),
    onSuccess: refresh,
  });
}

export function useDisableMfa() {
  const refresh = useRefreshMe();
  return useMutation({
    mutationFn: (password: string) => http.post<void>("/api/auth/mfa/disable", { password }),
    onSuccess: refresh,
  });
}

export type SessionInfo = {
  id: string;
  created_at: string;
  last_seen_at: string;
  ip: string | null;
  user_agent: string | null;
  remember: boolean;
  current: boolean;
};

export function useSessions() {
  return useQuery({ queryKey: ["sessions"], queryFn: () => http.get<SessionInfo[]>("/api/auth/sessions") });
}

export function useEndSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => http.del(`/api/auth/sessions/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sessions"] }),
  });
}

export function useLogout() {
  const reset = useResetWith();
  return useMutation({
    mutationFn: () => http.post<void>("/api/auth/logout"),
    onSettled: () => reset(null),
  });
}

export function useSwitchTenant() {
  const reset = useResetWith();
  return useMutation({
    mutationFn: (tenantId: string) => http.post<Me>("/api/auth/switch-tenant", { tenant_id: tenantId }),
    onSuccess: (me) => reset(me),
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) =>
      http.post<void>("/api/auth/password", body),
  });
}

export type ActivationInfo = { email: string; display_name: string; purpose: "activation" | "password_reset" };

export function useActivationInfo(token: string) {
  return useQuery({
    queryKey: ["activation", token],
    queryFn: () => http.post<ActivationInfo>("/api/auth/activation/info", { token }),
    enabled: !!token,
    retry: false,
  });
}

export function useActivate(token: string) {
  const reset = useResetWith();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (password: string) => http.post<LoginResult>("/api/auth/activation", { token, password }),
    onSuccess: async (r) => {
      if (r.me) reset(r.me);
      else {
        qc.clear();
        await qc.fetchQuery({ queryKey: ME_KEY, queryFn: () => http.get<Me>("/api/auth/me") });
      }
    },
  });
}

export type Invitation = { tenant_id: string; tenant_name: string; invited_by: string | null; expires_at: string };

export function useInvitations() {
  return useQuery({ queryKey: ["invitations"], queryFn: () => http.get<Invitation[]>("/api/auth/invitations") });
}

export function useAnswerInvitation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ tenantId, accept }: { tenantId: string; accept: boolean }) =>
      http.post<void>(`/api/auth/invitations/${tenantId}/${accept ? "accept" : "decline"}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["invitations"] });
      qc.invalidateQueries({ queryKey: ME_KEY });
    },
  });
}
