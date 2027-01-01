// Gemeinsames der Portalseiten: Datentypen, Anfragen, Kopf und Fuß.
export type File = { id: string; filename: string; content_type: string; size: number };
export type Action = {
  key: string;
  label: string;
  primary: boolean;
  comment: "optional" | "required";
  open_label: string | null;
  summary: boolean;
  checks: [string, string][];
};
export type Line = { title: string; text: string | null; quantity: string; total: string; note: string | null };
export type LegalDocument = File & { kind: string; label: string };
export type Result = { label: string; good: boolean; name: string; at: string; comment: string | null };
export type Info = {
  company: string;
  phone: string | null;
  email: string | null;
  imprint_url: string | null;
  privacy_url: string | null;
  withdrawal: boolean;
  login: boolean;
};
export type View = Info & {
  /** Adresse der Routen für Dateien und Antwort */
  base: string;
  title: string;
  reference: string;
  message: string | null;
  files: File[];
  /** Dateien nur als Liste, ohne Vorschau */
  files_as_list: boolean;
  actions: Action[];
  result: Result | null;
  notice: string | null;
  lines: Line[];
  total: string | null;
  total_note: string | null;
  hints: string[];
  documents: LegalDocument[];
  order_info: string | null;
  contract: string | null;
  shipping: { text: string; number: string | null; url: string | null }[];
};

/** Vorgang aus der Übersicht: https://…/#v/<Art>/<ID> */
export const ITEM = "v/";
export const OVERVIEW = "uebersicht";
export const OFFLINE = "Keine Verbindung. Bitte versuchen Sie es noch einmal.";
export const BROKEN = "Das hat nicht geklappt. Bitte versuchen Sie es noch einmal.";
export class Failure extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export const post = <T,>(path: string, body: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "AuvoERP" },
    body: JSON.stringify(body),
  });

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Failure(OFFLINE, 0);
  }
  const data = await response.json().catch(() => null);
  if (response.ok) return data as T;
  const detail = data?.detail;
  const text = typeof detail === "string" ? detail : detail?.[0]?.msg;
  throw new Failure(text ?? BROKEN, response.status);
}

/** Kopf mit „Vertrag widerrufen“: muss jederzeit gut sichtbar sein (§ 356a BGB). */
export function Head({ info, onWithdraw }: { info: Info; onWithdraw?: () => void }) {
  return (
    <header className="top">
      <span>{info.company}</span>
      {info.withdrawal && onWithdraw && (
        <button type="button" className="small" onClick={onWithdraw}>
          Vertrag widerrufen
        </button>
      )}
    </header>
  );
}

export function Foot({ info: view }: { info: Info }) {
  return (
      <footer>
        {(view.phone || view.email) && (
          <p>
            Fragen? {view.phone && <a href={`tel:${view.phone.replace(/[^\d+]/g, "")}`}>{view.phone}</a>}
            {view.phone && view.email && " · "}
            {view.email && <a href={`mailto:${view.email}`}>{view.email}</a>}
          </p>
        )}
        <p>
          {view.imprint_url && (
            <a href={view.imprint_url} target="_blank" rel="noreferrer">
              Impressum
            </a>
          )}
          {view.imprint_url && view.privacy_url && " · "}
          {view.privacy_url && (
            <a href={view.privacy_url} target="_blank" rel="noreferrer">
              Datenschutz
            </a>
          )}
        </p>
      </footer>
  );
}
