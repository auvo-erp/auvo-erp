import { describe, expect, it } from "vitest";

import type { MessageDetail } from "./api";
import { applyTemplate, draftPreset, forwardPreset, hasOthers, replyPreset, splitAddresses, withoutQuote } from "./compose";

const ME = "chef@example.com";
const MAIL: MessageDetail = {
  id: "m1",
  mailbox_id: null,
  mailbox_name: null,
  mailbox_role: "inbox",
  sender_addr: "kunde@example.com",
  sender_name: "Muster GmbH",
  subject: "Freigabe",
  received_at: "2026-12-01T10:00:00Z",
  seen: true,
  flagged: false,
  answered: false,
  status: "read",
  party_id: "p1",
  party_name: "Muster GmbH",
  contact_id: null,
  suggestion_party_id: null,
  suggestion_party_name: null,
  attachments: 1,
  to_addrs: ["Chef@example.com", "druck@example.com"],
  cc_addrs: ["buero@example.com", "kunde@example.com"],
  bcc_addrs: [],
  body_text: "Passt so.\n> alt",
  body_html: null,
  size: 1,
  files: [{ id: "f1", filename: "scan.pdf", content_type: "application/pdf", size: 10, is_inline: false, cid: null }],
  forward_address: "belege@example.com",
  my_email: ME,
};

describe("Mail schreiben", () => {
  it("trennt Adressen und nimmt Namen weg", () => {
    expect(splitAddresses("a@example.com, Frau B <b@example.com>;c@example.com ,")).toEqual([
      "a@example.com",
      "b@example.com",
      "c@example.com",
    ]);
  });

  it("antwortet dem Absender, auf Wunsch allen ohne die eigene Adresse", () => {
    const one = replyPreset(MAIL, ME, "Gruß\nChef", false);
    expect([one.to, one.cc, one.subject]).toEqual(["kunde@example.com", "", "Re: Freigabe"]);
    expect(one.body).toContain("\n\n-- \nGruß\nChef\n\nAm ");
    expect(one.body).toContain("schrieb Muster GmbH:\n> Passt so.\n>> alt\n");
    const all = replyPreset({ ...MAIL, subject: "RE: Freigabe" }, ME, null, true);
    expect([all.to, all.cc, all.subject]).toEqual(["kunde@example.com, druck@example.com", "buero@example.com", "RE: Freigabe"]);
    expect(hasOthers(MAIL, ME)).toBe(true);
    expect(hasOthers({ ...MAIL, to_addrs: [ME], cc_addrs: [] }, ME)).toBe(false);
  });

  it("antwortet auf eine eigene Mail deren Empfänger", () => {
    expect(replyPreset({ ...MAIL, sender_addr: ME, to_addrs: ["kunde@example.com"] }, ME, null, false).to).toBe("kunde@example.com");
  });

  it("leitet mit Anhängen weiter und öffnet Entwürfe unverändert", () => {
    const fwd = forwardPreset(MAIL, null);
    expect([fwd.to, fwd.subject, fwd.attachments.length]).toEqual(["belege@example.com", "Fwd: Freigabe", 1]);
    expect(fwd.body).toContain("Von: Muster GmbH <kunde@example.com>");
    const draft = draftPreset({ ...MAIL, bcc_addrs: ["still@example.com"] });
    expect([draft.body, draft.bcc, draft.draftId]).toEqual([MAIL.body_text, "still@example.com", "m1"]);
  });

  it("setzt eine Vorlage vor Signatur und Zitat", () => {
    expect(applyTemplate("Alt\n\n-- \nGruß", "\n\n-- \nGruß", "Neu\n")).toBe("Neu\n\n-- \nGruß");
    expect(applyTemplate("geändert", "\n\n-- \nGruß", "Neu")).toBe("Neu");
  });

  it("zeigt in der Unterhaltung nur den eigenen Text", () => {
    expect(withoutQuote("Danke!\n\nAm 01.12.2026 schrieb Muster:\n> Passt so.")).toBe("Danke!");
    expect(withoutQuote("Siehe unten\n> alt\n> älter\n")).toBe("Siehe unten");
    expect(withoutQuote("> Frage?\nAntwort")).toBe("> Frage?\nAntwort");
    expect(withoutQuote("> nur Zitat")).toBe("> nur Zitat");
  });
});
