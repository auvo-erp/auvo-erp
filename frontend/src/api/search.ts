import { queryOptions } from "@tanstack/react-query";

import { http } from "./http";

export type SearchHit = {
  id: string;
  title: string;
  path: string;
  number: string | null;
  subtitle: string | null;
  day: string | null;
  amount: string | null;
  status: string | null;
  /** Nummer genau eingegeben */
  exact: boolean;
};

export type SearchGroup = {
  key: string;
  label: string;
  /** Liste, die `?q=` versteht */
  list_path: string | null;
  total: number;
  hits: SearchHit[];
};

export type SearchResult = { groups: SearchGroup[]; failed: string[] };

/** Ab so vielen Zeichen sucht der Server. */
export const MIN_SEARCH = 2;

/** Globale Suche (POST, damit Suchbegriffe nicht in Zugriffsprotokollen stehen). */
export const searchOptions = (q: string) =>
  queryOptions({
    queryKey: ["search", q],
    queryFn: () => http.post<SearchResult>("/api/search", { q }),
    enabled: q.length >= MIN_SEARCH,
    staleTime: 10_000,
    gcTime: 60_000,
    retry: false,
  });
