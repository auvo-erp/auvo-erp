import { describe, expect, it } from "vitest";

import { apiStatus, checkFiles, type Import, invoiceLink, MAX_SIZE, nextStep, statusLabel } from "./importApi";

function file(name: string, size = 10): File {
  const f = new File(["x"], name);
  Object.defineProperty(f, "size", { value: size });
  return f;
}

const BASE: Import = {
  id: "1",
  source: "upload",
  mail_from: null,
  mail_subject: null,
  mail_path: null,
  received_at: null,
  filename: "re.pdf",
  size: 10,
  has_file: true,
  attachments: [],
  format: "pdf_text",
  format_label: "PDF (Text)",
  status: "duplicate",
  duplicate_reason: "number",
  message: null,
  supplier_name: "Papierwerk Muster GmbH",
  invoice_number: "RE-1",
  total_gross: "69.00",
  invoice_id: "2",
  invoice_state: "draft",
  invoice_doc_number: null,
  created_at: "2026-11-03T10:00:00Z",
  can_accept: true,
};

describe("Rechnungsimport", () => {
  it("prüft Dateien vor dem Hochladen", () => {
    const { ok, rejected } = checkFiles([file("a.PDF"), file("b.xml"), file("c.png"), file("d.pdf", MAX_SIZE + 1)]);
    expect(ok.map((f) => f.name)).toEqual(["a.PDF", "b.xml"]);
    expect(rejected).toEqual([
      { filename: "c.png", message: "Nur PDF oder XML (E-Rechnung)" },
      { filename: "d.pdf", message: "Die Datei ist größer als 20 MB" },
    ]);
    const many = checkFiles(Array.from({ length: 51 }, (_, i) => file(`${i}.pdf`)));
    expect(many.ok).toHaveLength(50);
    expect(many.rejected[0].message).toBe("Höchstens 50 Dateien auf einmal");
  });

  it("sagt, was zu tun ist", () => {
    expect(nextStep(BASE)).toMatch(/trotzdem übernehmen/);
    expect(nextStep({ ...BASE, duplicate_reason: "file" })).toBe("Datei gehört schon zu einem Beleg");
    expect(nextStep({ ...BASE, status: "unrecognized", duplicate_reason: null })).toMatch(/leeren Entwurf/);
    expect(nextStep({ ...BASE, status: "imported", duplicate_reason: null })).toBe("Entwurf prüfen und buchen");
    expect(nextStep({ ...BASE, status: "imported", duplicate_reason: null, invoice_state: "booked" })).toBeNull();
    const deleted = { ...BASE, status: "imported" as const, duplicate_reason: null, has_file: false, invoice_state: "deleted" as const };
    expect(nextStep(deleted)).toMatch(/Entwurf wurde gelöscht/);
  });

  it("filtert standardmäßig auf „Zu prüfen“", () => {
    expect(apiStatus(undefined)).toBe("open");
    expect(apiStatus("all")).toBeUndefined();
    expect(apiStatus("booked")).toBe("booked");
  });

  it("zeigt bei Übernommenen den Stand des Belegs", () => {
    const imp = { ...BASE, status: "imported" as const, duplicate_reason: null, has_file: false };
    const to = `/eingangsrechnungen/${BASE.invoice_id}`;
    expect(statusLabel(imp)).toBe("Entwurf");
    expect(invoiceLink(imp)).toEqual({ to, label: "Zum Entwurf" });
    const booked = { ...imp, invoice_state: "booked" as const, invoice_doc_number: "ER-2026-0007" };
    expect(statusLabel(booked)).toBe("Gebucht");
    expect(invoiceLink(booked)).toEqual({ to, label: "Zum Beleg ER-2026-0007" });
    expect(statusLabel({ ...booked, invoice_state: "cancelled" })).toBe("Storniert");
    const deleted = { ...imp, invoice_state: "deleted" as const };
    expect(statusLabel(deleted)).toBe("Entwurf gelöscht");
    expect(invoiceLink(deleted)).toBeNull();
    expect(statusLabel(BASE)).toBe("Dublette");
  });
});
