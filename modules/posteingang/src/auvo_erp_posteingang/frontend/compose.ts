// Vorbelegung und Textteile beim Schreiben einer Mail (ohne Oberfläche, damit es sich prüfen lässt).
import { formatDate } from "@auvo/core";

import type { Attachment, MessageDetail } from "./api";

export type ComposeKind = "new" | "reply" | "forward";

export type Preset = {
  kind: ComposeKind;
  to: string;
  cc: string;
  bcc: string;
  subject: string;
  body: string;
  /** Signatur und Zitat am Ende: Eine Vorlage ersetzt nur den Text davor */
  tail: string;
  attachments: Attachment[];
  originalId: string | null;
  draftId: string | null;
  partyId: string | null;
};

export const EMPTY: Preset = {
  kind: "new",
  to: "",
  cc: "",
  bcc: "",
  subject: "",
  body: "",
  tail: "",
  attachments: [],
  originalId: null,
  draftId: null,
  partyId: null,
};

/** „a@example.com, Name <b@example.com>; c@example.com“ → einzelne Adressen */
export function splitAddresses(value: string): string[] {
  return value
    .split(/[,;\n]+/)
    .map((x) => (/<([^<>]+)>/.exec(x)?.[1] ?? x).trim())
    .filter(Boolean);
}

export function signatureBlock(signature: string | null | undefined): string {
  return signature?.trim() ? `\n\n-- \n${signature.trim()}` : "";
}

const withPrefix = (prefix: string, subject: string | null) =>
  new RegExp(`^${prefix}:`, "i").test(subject ?? "") ? (subject ?? "") : `${prefix}: ${subject ?? ""}`;

/** Antwort, auf Wunsch an alle. Auf eine eigene Mail: an deren Empfänger. */
export function replyPreset(m: MessageDetail, own: string, signature: string | null, all: boolean): Preset {
  const me = own.toLowerCase();
  const mine = m.sender_addr?.toLowerCase() === me;
  const others = (list: string[], taken: string[]) =>
    [...new Set(list)].filter((a) => a.toLowerCase() !== me && !taken.includes(a));
  const to = mine ? m.to_addrs : [m.sender_addr ?? "", ...(all ? others(m.to_addrs, [m.sender_addr ?? ""]) : [])];
  const cc = all ? others(m.cc_addrs, to) : [];
  const when = m.received_at ? `Am ${formatDate(m.received_at)} schrieb` : "Es schrieb";
  const quote = m.body_text.trimEnd().split("\n").map((l) => (l.startsWith(">") ? `>${l}` : `> ${l}`)).join("\n");
  const tail = `${signatureBlock(signature)}\n\n${when} ${m.sender_name || m.sender_addr || "unbekannt"}:\n${quote}\n`;
  return {
    ...EMPTY,
    kind: "reply",
    to: to.filter(Boolean).join(", "),
    cc: cc.join(", "),
    subject: withPrefix("Re", m.subject),
    body: tail,
    tail,
    originalId: m.id,
    partyId: m.party_id,
  };
}

/** Gibt es außer dem Absender und mir noch jemanden? */
export function hasOthers(m: MessageDetail, own: string): boolean {
  const known = [own.toLowerCase(), m.sender_addr?.toLowerCase()];
  return [...m.to_addrs, ...m.cc_addrs].some((a) => !known.includes(a.toLowerCase()));
}

export function forwardPreset(m: MessageDetail, signature: string | null): Preset {
  const tail = [
    signatureBlock(signature),
    "",
    "---------- Weitergeleitete Nachricht ----------",
    `Von: ${m.sender_name ? `${m.sender_name} <${m.sender_addr ?? ""}>` : (m.sender_addr ?? "")}`,
    ...(m.received_at ? [`Datum: ${formatDate(m.received_at)}`] : []),
    `Betreff: ${m.subject ?? ""}`,
    `An: ${m.to_addrs.join(", ")}`,
    "",
    m.body_text,
  ].join("\n");
  return {
    ...EMPTY,
    kind: "forward",
    to: m.forward_address ?? "",
    subject: withPrefix("Fwd", m.subject),
    body: tail,
    tail,
    attachments: m.files,
    originalId: m.id,
    partyId: m.party_id,
  };
}

/** Entwurf weiterschreiben; der Bezug auf die beantwortete Mail bleibt auf dem Server erhalten. */
export function draftPreset(m: MessageDetail): Preset {
  return {
    ...EMPTY,
    to: m.to_addrs.join(", "),
    cc: m.cc_addrs.join(", "),
    bcc: m.bcc_addrs.join(", "),
    subject: m.subject ?? "",
    body: m.body_text,
    attachments: m.files,
    draftId: m.id,
    partyId: m.party_id,
  };
}

/** Vorlage einsetzen: Signatur und Zitat bleiben stehen, wenn sie noch unverändert am Ende sind. */
export function applyTemplate(body: string, tail: string, template: string): string {
  return tail && body.endsWith(tail) ? template.trimEnd() + tail : template;
}

/** Der eigene Text einer Mail ohne das angehängte Zitat, für die Unterhaltung. */
export function withoutQuote(text: string): string {
  const lines = text.split("\n");
  const start = lines.findIndex(
    (l, i) =>
      /^(Am|On|Es) .*(schrieb|wrote)\b.*:\s*$/.test(l) ||
      /^-{2,}\s*(Original|Ursprüngliche|Weitergeleitete)/i.test(l) ||
      (l.startsWith(">") && lines.slice(i).every((x) => x.startsWith(">") || !x.trim())),
  );
  const own = (start < 0 ? lines : lines.slice(0, start)).join("\n").trim();
  return own || text.trim();
}

export const formatSize = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;
