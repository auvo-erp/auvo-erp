// HTML-Vorschau sicher machen: cid-Bilder durch eigene Inline-URLs ersetzen, externe Bilder
// standardmäßig durch einen 1x1-Platzhalter ersetzen (Opt-in über einen Schalter). Seit 0.48
// sperrt zusätzlich eine Content-Security-Policy im iframe alles Externe (auch srcset, CSS-
// Hintergründe, Stylesheets, Schriften), damit keine Tracking-Pixel durchrutschen.

const PLACEHOLDER = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==";
const SRC = /src\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))/gi;

// externe Adressen außerhalb von src: srcset, url(…) in CSS, background-Attribut, poster
const OTHER_EXTERNAL = /(srcset\s*=\s*["']?[^"'>]*|url\(\s*["']?|background\s*=\s*["']?|poster\s*=\s*["']?)(https?:)?\/\//i;

/** Enthält die Mail externe Bilder (http/https oder protokollrelative URLs)? */
export function hasExternalImages(html: string): boolean {
  for (const match of html.matchAll(SRC)) {
    const url = (match[2] ?? match[3] ?? match[4] ?? "").trim();
    if (/^(https?:)?\/\//i.test(url)) return true;
  }
  return OTHER_EXTERNAL.test(html);
}

/** Content-Security-Policy für das iframe: nichts laden außer eingebetteten Daten und den
 * Inline-Bildern der App (`origin`); externe Bilder nur mit `allowExternal`. Stylesheets,
 * Schriften, Skripte, Formulare und Frames bleiben immer gesperrt. */
export function mailPolicy(origin: string, allowExternal: boolean): string {
  const images = ["data:", origin, ...(allowExternal ? ["https:", "http:"] : [])].join(" ");
  return `default-src 'none'; img-src ${images}; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'`;
}

function escapeAttr(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
}

/**
 * `src` in der HTML-Mail umschreiben:
 * - `cid:…` → Inline-URL des Anhangs (oder Platzhalter, wenn unbekannt/nicht als Bild freigegeben),
 * - externe Bilder → Platzhalter, außer `allowExternal` ist gesetzt.
 */
export function prepareHtml(
  html: string,
  inlineByCid: ReadonlyMap<string, string>,
  allowExternal: boolean,
  origin = "",
): string {
  const policy = `<meta http-equiv="Content-Security-Policy" content="${escapeAttr(mailPolicy(origin, allowExternal))}">`;
  // die Richtlinie steht vor dem Inhalt der Mail und gilt so für alles, was danach kommt
  return policy + rewriteSrc(html, inlineByCid, allowExternal);
}

function rewriteSrc(html: string, inlineByCid: ReadonlyMap<string, string>, allowExternal: boolean): string {
  return html.replace(SRC, (_whole, _quoted, dq, sq, bare) => {
    const url = (dq ?? sq ?? bare ?? "").trim();
    if (/^cid:/i.test(url)) {
      const cid = url.slice(4).replace(/^<|>$/g, "");
      const mapped = inlineByCid.get(cid) ?? inlineByCid.get(cid.toLowerCase());
      return mapped ? `src="${mapped}"` : `src="${PLACEHOLDER}"`;
    }
    if (!allowExternal && /^(https?:)?\/\//i.test(url)) return `src="${PLACEHOLDER}"`;
    return _whole;
  });
}
