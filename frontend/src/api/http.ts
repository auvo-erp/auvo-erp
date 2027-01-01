// Schlanker HTTP-Client für die AuVo-API mit verständlichen Fehlermeldungen.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** Feldfehler aus der Validierung, Schlüssel z. B. "company_name" oder "addresses.0.city" */
    public fields: Record<string, string> = {},
  ) {
    super(message);
  }
}

type Detail = string | { loc?: (string | number)[]; msg?: string }[] | undefined;

function parseDetail(detail: Detail, fallback: string): { message: string; fields: Record<string, string> } {
  if (typeof detail === "string") return { message: detail, fields: {} };
  if (!Array.isArray(detail)) return { message: fallback, fields: {} };

  const fields: Record<string, string> = {};
  const general: string[] = [];
  for (const d of detail) {
    const msg = (d.msg ?? "Ungültige Eingabe").replace(/^Value error, /, "");
    const path = (d.loc ?? []).filter((p) => p !== "body").join(".");
    if (path) fields[path] = msg;
    else general.push(msg);
  }
  const message = general[0] ?? Object.values(fields)[0] ?? fallback;
  return { message, fields };
}

/** Ereignis, wenn die API „nicht angemeldet“ meldet (Sitzung abgelaufen, abgemeldet). */
export const UNAUTHORIZED_EVENT = "auvo:unauthorized";

// Bei diesen Pfaden ist 401 eine normale Antwort (falsches Passwort; „angemeldet?“ wertet
// useMe selbst aus), kein Ereignis „Sitzung beendet“
const AUTH_FORMS = ["/api/auth/login", "/api/auth/activation", "/api/auth/password-forgot", "/api/auth/me"];

async function send(method: string, path: string, body?: unknown, accept = "application/json"): Promise<Response> {
  const form = body instanceof FormData;
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      Accept: accept,
      // Kennzeichnung gegen Cross-Site-Request-Forgery, prüft das Backend bei ändernden Anfragen
      "X-Requested-With": "AuvoERP",
      // Bei FormData setzt der Browser Content-Type samt Trennzeichen selbst
      ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}),
    },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  if (res.status === 401 && !AUTH_FORMS.some((p) => path.startsWith(p))) {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
  return res;
}

async function fail(res: Response): Promise<never> {
  const data = await res.json().catch(() => undefined);
  const { message, fields } = parseDetail(data?.detail, `${res.status} ${res.statusText}`);
  throw new ApiError(res.status, message, fields);
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await send(method, path, body);
  if (res.status === 204) return undefined as T;
  if (!res.ok) return fail(res);
  return (await res.json().catch(() => undefined)) as T;
}

/** Binäre Antwort (PDF, Bild); Fehler kommen wie sonst als ApiError. */
async function blob(method: string, path: string, body?: unknown): Promise<Blob> {
  const res = await send(method, path, body, "*/*");
  if (!res.ok) return fail(res);
  return res.blob();
}

export const http = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T = void>(path: string) => request<T>("DELETE", path),
  /** multipart/form-data, z. B. mit Dateien */
  upload: <T>(path: string, form: FormData, method: "POST" | "PUT" = "POST") => request<T>(method, path, form),
  /** Datei als Blob holen, z. B. eine PDF-Vorschau (auch per POST, dann mit Anfragekörper) */
  blob: (path: string, method: "GET" | "POST" = "GET", body?: unknown) =>
    blob(method, path, method === "POST" ? (body ?? {}) : undefined),
};

/** Blob als Datei speichern (Download im Browser). */
export function saveBlob(data: Blob, filename: string): void {
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}
