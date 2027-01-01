// Datenzugriff für das Modul Produktion (/api/produktion).
import { http, query, useMutation, useQuery, useQueryClient } from "@auvo/core";

export const KEY = ["produktion"] as const;

export type RecipeLine = {
  id?: string;
  kind: string;
  item_id: string | null;
  item_number: string | null;
  item_name: string | null;
  unit: string | null;
  quantity_per_unit: string;
  waste_percent: string;
};

export type Recipe = {
  id: string;
  item_id: string;
  item_number: string;
  item_name: string;
  unit: string;
  active: boolean;
  notes: string | null;
  lines: RecipeLine[];
};

export type Shortage = {
  item_id: string;
  number: string | null;
  name: string | null;
  unit: string | null;
  required: string;
  available: string;
  missing: string;
};

export type Checks = {
  shortages: Shortage[];
  warnings: string[];
  labor_hours: string;
  days_needed: number;
};

export type OrderLine = Omit<RecipeLine, "id"> & {
  id: string;
  required_quantity: string;
  unit_price_net: string | null;
};

export type Completion = {
  id: string;
  quantity: string;
  completion_date: string;
  notes: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  lines: { id: string; kind: string; actual_quantity: string }[];
};

export type Order = {
  id: string;
  number: string;
  recipe_id: string | null;
  product_item_id: string;
  product_number: string;
  product_name: string;
  unit: string;
  quantity: string;
  completed_quantity: string;
  status: string;
  start_date: string | null;
  due_date: string | null;
  external_order_id: string | null;
  notes: string | null;
  material_cost: string | null;
  labor_cost: string | null;
  overhead_cost: string | null;
  total_cost: string | null;
  cost_per_unit: string | null;
  sell_price_net: string | null;
  margin_per_unit: string | null;
  labor_hours: string | null;
  lines: OrderLine[];
  checks: Checks | null;
  completions: Completion[];
};

export type ItemChoice = { id: string; number: string; name: string; unit: string };

function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: KEY });
}

export function useRecipes() {
  return useQuery({ queryKey: [...KEY, "recipes"], queryFn: () => http.get<Recipe[]>("/api/produktion/recipes") });
}

export function useOrders(status?: string, q?: string) {
  return useQuery({
    queryKey: [...KEY, "orders", status, q],
    queryFn: () => http.get<Order[]>(`/api/produktion/orders${query({ status, q })}`),
    placeholderData: (previous) => previous,
  });
}

export function useOrder(id: string | undefined) {
  return useQuery({
    queryKey: [...KEY, "order", id],
    queryFn: () => http.get<Order>(`/api/produktion/orders/${id}`),
    enabled: !!id,
  });
}

export function useShortages() {
  return useQuery({
    queryKey: [...KEY, "shortages"],
    queryFn: () => http.get<Shortage[]>("/api/produktion/shortages"),
  });
}

export function useItemChoices(usage: "material" | "finished" | "product", q: string) {
  return useQuery({
    queryKey: [...KEY, "items", usage, q],
    queryFn: () => http.get<ItemChoice[]>(`/api/produktion/items${query({ usage, q })}`),
  });
}

export function useSaveRecipe() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { item_id: string; notes: string | null; lines: unknown[] }) =>
      http.put<Recipe>("/api/produktion/recipes", body),
    onSuccess: invalidate,
  });
}

export function useCreateOrder() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => http.post<Order>("/api/produktion/orders", body),
    onSuccess: invalidate,
  });
}

export function useCompleteOrder() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; finished_quantity: string; completion_date: string; notes: string | null; actuals: Record<string, string> }) =>
      http.post<Order>(`/api/produktion/orders/${v.id}/complete`, v),
    onSuccess: invalidate,
  });
}

export function useCancelCompletion() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; reason: string }) =>
      http.post<Order>(`/api/produktion/completions/${v.id}/cancel`, { reason: v.reason }),
    onSuccess: invalidate,
  });
}

export function useCancelOrder() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; reason: string }) =>
      http.post<Order>(`/api/produktion/orders/${v.id}/cancel`, { reason: v.reason }),
    onSuccess: invalidate,
  });
}
