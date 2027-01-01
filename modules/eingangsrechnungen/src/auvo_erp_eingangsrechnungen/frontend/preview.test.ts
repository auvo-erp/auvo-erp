import { describe, expect, it } from "vitest";

import { formatXml, previewFile } from "./preview";

describe("Belegvorschau", () => {
  it("zeigt zuerst PDF oder Bild", () => {
    const xml = { id: "1", content_type: "application/xml" };
    const pdf = { id: "2", content_type: "application/pdf" };
    expect(previewFile([xml, pdf])).toBe(pdf);
    expect(previewFile([xml])).toBe(xml);
    expect(previewFile([])).toBeUndefined();
  });

  it("rückt XML ein", () => {
    const raw = '<?xml version="1.0"?><rsm:Invoice xmlns:rsm="urn:x"><rsm:ID>RE-1</rsm:ID><rsm:Note/><rsm:Seller><rsm:Name>Papierwerk</rsm:Name></rsm:Seller></rsm:Invoice>';
    expect(formatXml(raw)).toBe(
      [
        '<rsm:Invoice xmlns:rsm="urn:x">',
        "  <rsm:ID>RE-1</rsm:ID>",
        "  <rsm:Note/>",
        "  <rsm:Seller>",
        "    <rsm:Name>Papierwerk</rsm:Name>",
        "  </rsm:Seller>",
        "</rsm:Invoice>",
      ].join("\n"),
    );
    expect(formatXml("kein <xml")).toBe("kein <xml");
  });
});
