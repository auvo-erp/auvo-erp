import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { CustomValues } from "./fields";
import { http, query } from "./http";

export type PartyKind = "company" | "sole_trader" | "person";
export type Role = "customer" | "supplier" | "prospect";
export type AddressKind = "billing" | "shipping" | "postal";
export type InvoiceFormat = "standard" | "pdf" | "zugferd" | "xrechnung";

export const KIND_LABEL: Record<PartyKind, string> = {
  company: "Firma",
  sole_trader: "Einzelunternehmer",
  person: "Privatperson",
};
export const ROLE_LABEL: Record<Role, string> = {
  customer: "Kunde",
  supplier: "Lieferant",
  prospect: "Interessent",
};
export const ADDRESS_KIND_LABEL: Record<AddressKind, string> = {
  billing: "Rechnungsadresse",
  shipping: "Lieferadresse",
  postal: "Postanschrift",
};
export const INVOICE_FORMAT_LABEL: Record<InvoiceFormat, string> = {
  standard: "Standard (wie in den Rechnungseinstellungen)",
  pdf: "Nur PDF / Papier",
  zugferd: "ZUGFeRD",
  xrechnung: "XRechnung",
};

export type PartyListItem = {
  id: string;
  number: string;
  kind: PartyKind;
  display_name: string;
  is_customer: boolean;
  is_supplier: boolean;
  is_prospect: boolean;
  email: string | null;
  phone: string | null;
  city: string | null;
  primary_contact: string | null;
  archived: boolean;
  /** nur noch wegen einer Aufbewahrungspflicht gespeichert (seit 0.70) */
  locked?: boolean;
  no_marketing?: boolean;
};

export type PartyList = { items: PartyListItem[]; total: number; limit: number; offset: number };

export type Contact = {
  id: string;
  salutation: string | null;
  first_name: string | null;
  last_name: string;
  position: string | null;
  department: string | null;
  email: string | null;
  phone: string | null;
  mobile: string | null;
  is_primary: boolean;
  notes: string | null;
  custom: CustomValues;
};

export type Address = {
  id: string;
  kind: AddressKind;
  street: string;
  street2: string | null;
  postal_code: string;
  city: string;
  country: string;
  is_default: boolean;
};

/** Bankverbindung des Kunden (IBAN ohne Leerzeichen) */
export type BankAccount = {
  id: string;
  iban: string;
  bic: string | null;
  holder: string | null;
  note: string | null;
};

export type BankAccountInput = Omit<BankAccount, "id">;

/** IBAN in Vierergruppen: DE02 1203 0000 0000 2020 51 */
export function formatIban(iban: string): string {
  return iban.replace(/\s/g, "").toUpperCase().replace(/(.{4})(?=.)/g, "$1 ");
}

/** Vergleich des BZSt: stimmt, stimmt nicht, nicht angefragt, vom Land nicht mitgeteilt. */
export type VatMatch = "A" | "B" | "C" | "D" | null;
/** Auskunft des Bundeszentralamts für Steuern zu einer USt-IdNr. (seit 0.98) */
export type VatCheck = {
  id: string;
  vat_id: string;
  valid: boolean;
  status: string;
  message: string;
  company_name: string | null;
  street: string | null;
  postal_code: string | null;
  city: string | null;
  name_result: VatMatch;
  street_result: VatMatch;
  postal_code_result: VatMatch;
  city_result: VatMatch;
  checked_at: string;
};

export type Party = {
  id: string;
  number: string;
  kind: PartyKind;
  display_name: string;
  company_name: string | null;
  legal_form: string | null;
  salutation: string | null;
  first_name: string | null;
  last_name: string | null;
  is_customer: boolean;
  is_supplier: boolean;
  is_prospect: boolean;
  email: string | null;
  phone: string | null;
  website: string | null;
  vat_id: string | null;
  tax_number: string | null;
  leitweg_id: string | null;
  /** eigene Adresse für Rechnungen und Mahnungen (sonst Ansprechpartner bzw. E-Mail) */
  invoice_email: string | null;
  invoice_format: InvoiceFormat;
  payment_terms_days: number;
  /** Skonto des Kunden (Dezimal als Text, z. B. "2.00"); null = Standard der Rechnungen */
  skonto_percent: string | null;
  skonto_days: number | null;
  tags: string[];
  notes: string | null;
  custom: CustomValues;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  /** gesperrt nach Datenschutzrecht (seit 0.70): nur noch ansehen */
  locked_at?: string | null;
  locked_until?: string | null;
  /** Werbesperre (seit 0.71) */
  no_marketing?: boolean;
  /** schuldet die Umsatzsteuer selbst (§ 13b UStG, seit 0.96), Vorgabe für neue Belege */
  reverse_charge?: boolean;
  contacts: Contact[];
  addresses: Address[];
  bank_accounts: BankAccount[];
  /** letzte Prüfung der heutigen USt-IdNr. (seit 0.98) */
  vat_check?: VatCheck | null;
};

export type ContactInput = Omit<Contact, "id">;
export type AddressInput = Omit<Address, "id">;
export type PartyInput = Omit<
  Party,
  | "id"
  | "number"
  | "display_name"
  | "created_at"
  | "updated_at"
  | "archived_at"
  | "locked_at"
  | "locked_until"
  | "contacts"
  | "addresses"
  | "bank_accounts"
> & {
  number?: string | null;
  contacts?: ContactInput[];
  addresses?: AddressInput[];
  /** nur beim Anlegen (seit 0.58) */
  bank_accounts?: { iban: string; bic: string | null; holder: string | null; note: string | null }[];
};

export type PartyListParams = {
  q?: string;
  role?: Role;
  /** Kundenliste: ohne reine Lieferanten */
  no_pure_suppliers?: boolean;
  archived?: boolean;
  sort?: string;
  limit: number;
  offset: number;
};

export function useParties(params: PartyListParams) {
  return useQuery({
    queryKey: ["parties", params],
    queryFn: () => http.get<PartyList>(`/api/parties${query(params)}`),
    placeholderData: keepPreviousData,
  });
}

export function useParty(id: string | undefined) {
  return useQuery({
    queryKey: ["party", id],
    queryFn: () => http.get<Party>(`/api/parties/${id}`),
    enabled: !!id,
  });
}

function useInvalidate(id?: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["parties"] });
    if (id) qc.invalidateQueries({ queryKey: ["party", id] });
  };
}

export function useCreateParty() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: PartyInput) => http.post<Party>("/api/parties", body),
    onSuccess: invalidate,
  });
}

export function useUpdateParty(id: string) {
  const invalidate = useInvalidate(id);
  return useMutation({
    mutationFn: (body: Partial<PartyInput> & { archived?: boolean }) =>
      http.patch<Party>(`/api/parties/${id}`, body),
    onSuccess: invalidate,
  });
}

/** USt-IdNr. beim BZSt prüfen; überträgt Name und Rechnungsadresse. */
export function useCheckVatId(id: string) {
  const invalidate = useInvalidate(id);
  return useMutation({ mutationFn: () => http.post<VatCheck>(`/api/parties/${id}/vat-checks`, {}), onSuccess: invalidate });
}

export function useContactMutations(partyId: string) {
  const invalidate = useInvalidate(partyId);
  const base = `/api/parties/${partyId}/contacts`;
  return {
    add: useMutation({
      mutationFn: (body: Partial<ContactInput>) => http.post<Contact>(base, body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, ...body }: Partial<Contact> & { id: string }) =>
        http.patch<Contact>(`${base}/${id}`, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({ mutationFn: (id: string) => http.del(`${base}/${id}`), onSuccess: invalidate }),
  };
}

export function useAddressMutations(partyId: string) {
  const invalidate = useInvalidate(partyId);
  const base = `/api/parties/${partyId}/addresses`;
  return {
    add: useMutation({
      mutationFn: (body: Partial<AddressInput>) => http.post<Address>(base, body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, ...body }: Partial<Address> & { id: string }) =>
        http.patch<Address>(`${base}/${id}`, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({ mutationFn: (id: string) => http.del(`${base}/${id}`), onSuccess: invalidate }),
  };
}

export function useBankAccountMutations(partyId: string) {
  const invalidate = useInvalidate(partyId);
  const base = `/api/parties/${partyId}/bank-accounts`;
  return {
    add: useMutation({
      mutationFn: (body: BankAccountInput) => http.post<BankAccount>(base, body),
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: ({ id, ...body }: Partial<BankAccountInput> & { id: string }) =>
        http.patch<BankAccount>(`${base}/${id}`, body),
      onSuccess: invalidate,
    }),
    remove: useMutation({ mutationFn: (id: string) => http.del(`${base}/${id}`), onSuccess: invalidate }),
  };
}

/**
 * Liste, zu der ein Partner gehört: reine Lieferanten unter „Lieferanten“, alle anderen unter
 * „Kunden“ (für Zurück-Links und Brotkrumen).
 */
export function partyList(p?: { is_customer: boolean; is_supplier: boolean; is_prospect: boolean }) {
  return p?.is_supplier && !p.is_customer && !p.is_prospect
    ? { to: "/lieferanten", label: "Lieferanten" }
    : { to: "/kunden", label: "Kunden" };
}

export function roles(p: { is_customer: boolean; is_supplier: boolean; is_prospect: boolean }): Role[] {
  return (["customer", "supplier", "prospect"] as Role[]).filter((r) => p[`is_${r}`]);
}
