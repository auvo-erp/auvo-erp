import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "../test/api";
import { ApiError, http, query, UNAUTHORIZED_EVENT } from "./http";

function lastInit(fetchMock: ReturnType<typeof mockApi>): RequestInit {
  return fetchMock.mock.calls.at(-1)![1] as RequestInit;
}

describe("http", () => {
  afterEach(() => vi.restoreAllMocks());

  it("setzt die CSRF-Kennzeichnung und JSON bei ändernden Anfragen", async () => {
    const fetchMock = mockApi({ "POST /api/parties": () => [201, { id: "1" }] });
    expect(await http.post("/api/parties", { a: 1 })).toEqual({ id: "1" });
    const init = lastInit(fetchMock);
    const headers = init.headers as Record<string, string>;
    expect(headers["X-Requested-With"]).toBe("AuvoERP");
    expect(headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
    expect(init.credentials).toBe("same-origin");
  });

  it("lässt den Content-Type bei FormData dem Browser", async () => {
    const fetchMock = mockApi({ "POST /api/upload": () => [201, {}] });
    const form = new FormData();
    form.append("data", "{}");
    await http.upload("/api/upload", form);
    const init = lastInit(fetchMock);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
    expect(init.body).toBe(form);
  });

  it("liefert bei 204 nichts", async () => {
    mockApi({ "DELETE /api/x": () => [204] });
    expect(await http.del("/api/x")).toBeUndefined();
  });

  it("ordnet Feldfehler der Validierung den Feldern zu", async () => {
    mockApi({
      "POST /api/parties": () => [
        422,
        {
          detail: [
            { loc: ["body", "company_name"], msg: "Value error, Firmenname fehlt" },
            { loc: ["body", "addresses", 0, "city"], msg: "Ort fehlt" },
          ],
        },
      ],
    });
    const err = await http.post("/api/parties", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    const api = err as ApiError;
    expect(api.status).toBe(422);
    expect(api.fields).toEqual({ company_name: "Firmenname fehlt", "addresses.0.city": "Ort fehlt" });
    expect(api.message).toBe("Firmenname fehlt");
  });

  it("nimmt allgemeine Fehler und Text-Details als Meldung", async () => {
    mockApi({
      "POST /api/a": () => [422, { detail: [{ loc: ["body"], msg: "Ungültig" }] }],
      "GET /api/b": () => [409, { detail: "Schon vorhanden" }],
    });
    await expect(http.post("/api/a")).rejects.toMatchObject({ message: "Ungültig", fields: {} });
    await expect(http.get("/api/b")).rejects.toMatchObject({ status: 409, message: "Schon vorhanden" });
  });

  it("fällt ohne JSON auf den Statustext zurück", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("kaputt", { status: 500, statusText: "Server Error" })));
    await expect(http.get("/api/x")).rejects.toMatchObject({ status: 500, message: "500 Server Error" });
  });

  it("meldet abgelaufene Sitzungen, aber nicht falsche Passwörter", async () => {
    mockApi({
      "GET /api/parties": () => [401, { detail: "Sitzung abgelaufen" }],
      "POST /api/auth/login": () => [401, { detail: "E-Mail oder Passwort falsch" }],
      "POST /api/auth/activation": () => [401, { detail: "Link ungültig" }],
      "POST /api/auth/password-forgot": () => [401, { detail: "x" }],
    });
    const listener = vi.fn<(e: Event) => void>();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    try {
      await http.post("/api/auth/login", {}).catch(() => {});
      await http.post("/api/auth/activation", {}).catch(() => {});
      await http.post("/api/auth/password-forgot", {}).catch(() => {});
      expect(listener).not.toHaveBeenCalled();
      await http.get("/api/parties").catch(() => {});
      expect(listener).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener(UNAUTHORIZED_EVENT, listener);
    }
  });
});

describe("query", () => {
  it("lässt leere Werte weg und kodiert", () => {
    expect(query({ q: "Müller & Co", leer: "", n: null, u: undefined, archiv: false, ab: 0 })).toBe(
      "?q=M%C3%BCller+%26+Co&archiv=false&ab=0",
    );
  });

  it("liefert ohne Werte einen leeren Text", () => {
    expect(query({ a: undefined })).toBe("");
  });

  it("holt Dateien als Blob und meldet Fehler wie bei JSON", async () => {
    const fetchMock = mockApi({
      "POST /api/document-kinds/letter/preview": () => [200, { pdf: true }],
      "POST /api/document-kinds/x/preview": () => [503, { detail: "LibreOffice ist nicht installiert" }],
    });
    const data = await http.blob("/api/document-kinds/letter/preview", "POST");
    expect(await data.text()).toBe('{"pdf":true}');
    const headers = lastInit(fetchMock).headers as Record<string, string>;
    expect(headers["X-Requested-With"]).toBe("AuvoERP");
    await expect(http.blob("/api/document-kinds/x/preview", "POST")).rejects.toMatchObject({
      status: 503,
      message: "LibreOffice ist nicht installiert",
    });
  });
});

