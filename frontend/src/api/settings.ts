import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { http } from "./http";

export type NumberRange = {
  key: string;
  label: string;
  format: string;
  next_value: number;
  /** So sähe die nächste Nummer aus */
  preview: string;
  /** Schon Nummern vergeben: Startwert nicht mehr änderbar */
  used: boolean;
};

const RANGES_KEY = ["number-ranges"];

export function useNumberRanges() {
  return useQuery({ queryKey: RANGES_KEY, queryFn: () => http.get<NumberRange[]>("/api/number-ranges") });
}

export function useUpdateNumberRange(key: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { format?: string; next_value?: number }) =>
      http.patch<NumberRange>(`/api/number-ranges/${encodeURIComponent(key)}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: RANGES_KEY }),
  });
}
