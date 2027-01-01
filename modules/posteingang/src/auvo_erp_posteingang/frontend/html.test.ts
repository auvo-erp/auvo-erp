import { describe, expect, it } from "vitest";

import { hasExternalImages, mailPolicy, prepareHtml } from "./html";

const MAIL = [
  '<p>Hallo <img src="cid:logo1" alt="Logo"> <img src="https://tracker.example.com/pixel.gif">',
  '<img src="cid:unbekannt"> <img src="/lokal.png"></p>',
].join("");

describe("HTML-Vorschau", () => {
  it("erkennt externe Bilder", () => {
    expect(hasExternalImages(MAIL)).toBe(true);
    expect(hasExternalImages('<img src="cid:x">')).toBe(false);
  });

  it("ersetzt cid durch die Inline-URL und sperrt Externe per Platzhalter", () => {
    const out = prepareHtml(MAIL, new Map([["logo1", "/api/inline/logo"]]), false);
    expect(out).toContain('src="/api/inline/logo"');
    expect(out).not.toContain("tracker.example.com");
    expect(out).not.toContain("cid:unbekannt");
    expect(out).toContain('src="/lokal.png"');
  });

  it("lässt externe Bilder mit Opt-in unverändert", () => {
    const out = prepareHtml(MAIL, new Map(), true);
    expect(out).toContain("https://tracker.example.com/pixel.gif");
    expect(out).not.toContain("cid:logo1"); // unbekannte cid wird immer Platzhalter
  });

  it("erkennt externe Inhalte auch in srcset und CSS", () => {
    expect(hasExternalImages('<img srcset="https://t.example/a.gif 1x">')).toBe(true);
    expect(hasExternalImages('<div style="background:url(https://t.example/p.gif)">')).toBe(true);
    expect(hasExternalImages('<td background="//t.example/p.gif">')).toBe(true);
    expect(hasExternalImages('<div style="color:red">')).toBe(false);
  });

  it("setzt eine Content-Security-Policy vor die Mail", () => {
    const out = prepareHtml('<style>@import url(https://t.example/x.css)</style><p>Hi</p>', new Map(), false, "https://erp.example");
    expect(out.startsWith('<meta http-equiv="Content-Security-Policy"')).toBe(true);
    expect(out).toContain("default-src 'none'");
    expect(mailPolicy("https://erp.example", false)).toBe(
      "default-src 'none'; img-src data: https://erp.example; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'",
    );
    expect(mailPolicy("https://erp.example", true)).toContain("img-src data: https://erp.example https: http:");
    expect(mailPolicy("https://erp.example", true)).not.toContain("style-src 'unsafe-inline' http");
  });
});
