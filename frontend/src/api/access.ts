import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ME_KEY } from "./auth";
import { http } from "./http";

export type PermissionInfo = { key: string; label: string; group: string; module: string; description: string };

export type Role = {
  id: string;
  key: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
  user_count: number;
  group_count: number;
};

export type Group = {
  id: string;
  name: string;
  description: string | null;
  member_ids: string[];
  role_ids: string[];
};

export type UserAccess = { role_ids: string[]; group_ids: string[]; permissions: string[] };

export function usePermissionCatalog() {
  return useQuery({
    queryKey: ["permissions"],
    queryFn: () => http.get<PermissionInfo[]>("/api/access/permissions"),
    staleTime: 10 * 60_000,
  });
}

export function useRoles() {
  return useQuery({ queryKey: ["roles"], queryFn: () => http.get<Role[]>("/api/access/roles") });
}

export function useRole(id: string | undefined) {
  return useQuery({
    queryKey: ["role", id],
    queryFn: () => http.get<Role>(`/api/access/roles/${id}`),
    enabled: !!id,
  });
}

export function useGroups(enabled = true) {
  return useQuery({ queryKey: ["groups"], queryFn: () => http.get<Group[]>("/api/access/groups"), enabled });
}

export function useGroup(id: string | undefined) {
  return useQuery({
    queryKey: ["group", id],
    queryFn: () => http.get<Group>(`/api/access/groups/${id}`),
    enabled: !!id,
  });
}

export function useUserAccess(userId: string) {
  return useQuery({
    queryKey: ["user-access", userId],
    queryFn: () => http.get<UserAccess>(`/api/access/users/${userId}`),
  });
}

/** Rechte können sich für jeden geändert haben, auch für einen selbst. */
function useInvalidateAccess() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["roles", "role", "groups", "group", "user-access", ME_KEY[0], "menu"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

type RoleInput = { name: string; description: string | null; permissions: string[] };

export function useSaveRole(id: string | undefined) {
  const invalidate = useInvalidateAccess();
  return useMutation({
    mutationFn: (body: Partial<RoleInput>) =>
      id ? http.patch<Role>(`/api/access/roles/${id}`, body) : http.post<Role>("/api/access/roles", body),
    onSuccess: invalidate,
  });
}

export function useDeleteRole() {
  const invalidate = useInvalidateAccess();
  return useMutation({ mutationFn: (id: string) => http.del<void>(`/api/access/roles/${id}`), onSuccess: invalidate });
}

type GroupInput = { name: string; description: string | null; member_ids: string[]; role_ids: string[] };

export function useSaveGroup(id: string | undefined) {
  const invalidate = useInvalidateAccess();
  return useMutation({
    mutationFn: (body: Partial<GroupInput>) =>
      id ? http.patch<Group>(`/api/access/groups/${id}`, body) : http.post<Group>("/api/access/groups", body),
    onSuccess: invalidate,
  });
}

export function useDeleteGroup() {
  const invalidate = useInvalidateAccess();
  return useMutation({ mutationFn: (id: string) => http.del<void>(`/api/access/groups/${id}`), onSuccess: invalidate });
}

export function useSetUserRoles(userId: string) {
  const invalidate = useInvalidateAccess();
  return useMutation({
    mutationFn: (roleIds: string[]) => http.put<UserAccess>(`/api/access/users/${userId}/roles`, { role_ids: roleIds }),
    onSuccess: invalidate,
  });
}

/** Lesbare Beschreibung eines Rechts oder Musters. */
export function grantLabel(grant: string, catalog: PermissionInfo[] | undefined): string {
  if (grant === "*") return "Alle Rechte";
  if (grant === "*.read") return "Alle Leserechte";
  if (grant.endsWith(".*")) {
    const group = catalog?.find((p) => p.key.startsWith(grant.slice(0, -1)))?.group;
    return `${group ?? grant.slice(0, -2)}: alles`;
  }
  return catalog?.find((p) => p.key === grant)?.label ?? grant;
}
