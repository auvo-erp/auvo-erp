// Dauer und Tage: Eingabe, Anzeige, Zeiträume. Tage als "JJJJ-MM-TT".

const MAX = 24 * 60;

/** „1:30“, „1,5“, „2 h“, „90 min“, „1 h 30“ → Minuten; null, wenn es keine Dauer bis 24 Stunden ist. */
export function parseDuration(input: string, max = MAX): number | null {
  const s = input.trim().toLowerCase().replace(",", ".");
  let minutes = Number.NaN;
  let m = /^(\d+):([0-5]?\d)\s*(?:h|std)?$/.exec(s);
  if (m) minutes = Number(m[1]) * 60 + Number(m[2]);
  else if ((m = /^(\d+)\s*(?:m|min|minuten)$/.exec(s))) minutes = Number(m[1]);
  else if ((m = /^(\d+)\s*(?:h|std)\s*(\d+)\s*(?:m|min)?$/.exec(s))) minutes = Number(m[1]) * 60 + Number(m[2]);
  else if ((m = /^(\d*\.?\d+)\s*(?:h|std|stunden)?$/.exec(s))) minutes = Math.round(Number(m[1]) * 60);
  return minutes >= 1 && minutes <= max ? minutes : null;
}

export function formatMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")} h`;
}

/** Laufende Uhr: „1:05“ oder mit Sekunden „1:05:09“ */
export function clock(ms: number, seconds = false): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const two = (n: number) => String(n).padStart(2, "0");
  const text = `${Math.floor(total / 3600)}:${two(Math.floor(total / 60) % 60)}`;
  return seconds ? `${text}:${two(total % 60)}` : text;
}

export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function today(): string {
  return isoDay(new Date());
}

function shift(day: string, days: number): string {
  const [y, m, d] = day.split("-").map(Number);
  return isoDay(new Date(y, m - 1, d + days));
}

export type Range = { since: string; until: string };
export type RangeKey = "woche" | "letzte-woche" | "monat" | "letzter-monat" | "jahr" | "letztes-jahr";

export const RANGES: { key: RangeKey; label: string }[] = [
  { key: "woche", label: "Diese Woche" },
  { key: "letzte-woche", label: "Letzte Woche" },
  { key: "monat", label: "Dieser Monat" },
  { key: "letzter-monat", label: "Letzter Monat" },
  { key: "jahr", label: "Dieses Jahr" },
  { key: "letztes-jahr", label: "Letztes Jahr" },
];

/** Zeitraum ab dem Tag `now`; Wochen beginnen am Montag. */
export function range(key: RangeKey, now: string): Range {
  const [y, m, d] = now.split("-").map(Number);
  const monday = shift(now, -((new Date(y, m - 1, d).getDay() + 6) % 7));
  switch (key) {
    case "woche":
      return { since: monday, until: shift(monday, 6) };
    case "letzte-woche":
      return { since: shift(monday, -7), until: shift(monday, -1) };
    case "monat":
      return { since: isoDay(new Date(y, m - 1, 1)), until: isoDay(new Date(y, m, 0)) };
    case "letzter-monat":
      return { since: isoDay(new Date(y, m - 2, 1)), until: isoDay(new Date(y, m - 1, 0)) };
    case "jahr":
      return { since: `${y}-01-01`, until: `${y}-12-31` };
    case "letztes-jahr":
      return { since: `${y - 1}-01-01`, until: `${y - 1}-12-31` };
  }
}
