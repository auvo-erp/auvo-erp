// Beispieldaten für Tests (nur Tests, nie in der Oberfläche).
import type { Me } from "../api/auth";
import type { Letter } from "../api/letters";
import type { Party } from "../api/parties";

export const PARTY: Party = {
  id: "p1",
  number: "10001",
  kind: "company",
  display_name: "Brandt Logistik GmbH",
  company_name: "Brandt Logistik GmbH",
  legal_form: "GmbH",
  salutation: null,
  first_name: null,
  last_name: null,
  is_customer: true,
  is_supplier: false,
  is_prospect: false,
  email: "info@brandt.example.com",
  phone: null,
  website: null,
  vat_id: "DE123456789",
  tax_number: null,
  leitweg_id: null,
  invoice_email: null,
  invoice_format: "standard",
  payment_terms_days: 14,
  skonto_percent: null,
  skonto_days: null,
  tags: ["Fuhrpark"],
  notes: null,
  custom: {},
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  archived_at: null,
  bank_accounts: [],
  contacts: [
    {
      id: "c1",
      salutation: "Frau",
      first_name: "Jana",
      last_name: "Brandt",
      position: null,
      department: null,
      email: "jana@brandt.example.com",
      phone: null,
      mobile: null,
      is_primary: true,
      notes: null,
      custom: {},
    },
  ],
  addresses: [],
};

export const ME: Me = {
  user: { id: "u1", email: "chef@example.com", display_name: "Chef" },
  tenant: { id: "t1", name: "Standard", slug: "standard" },
  tenants: [],
  permissions: ["*"],
  mfa: { state: "ok", enabled: true, required: true, recovery_codes_left: 10 },
  modules: [],
};

export const LETTER: Letter = {
  id: "l1",
  party_id: "p1",
  contact_id: "c1",
  contact_name: "Jana Brandt",
  letter_date: "2026-12-07",
  subject: "Preisänderung 2027",
  body: "die Preise ändern sich.",
  filename: "Brief 2026-12-07 Preisänderung 2027.pdf",
  size: 12345,
  author: "Chef",
  created_at: "2026-12-07T10:00:00Z",
};
