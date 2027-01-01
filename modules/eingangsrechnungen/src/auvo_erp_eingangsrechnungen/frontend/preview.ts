// Hilfen für die Belegvorschau: welche Datei zuerst, XML lesbar einrücken.

/** Datei für die Vorschau: zuerst ein PDF oder Bild (bei einer XRechnung mit PDF das PDF),
 *  sonst die erste Datei. */
export function previewFile<T extends { content_type: string }>(files: T[]): T | undefined {
  return files.find((f) => !f.content_type.includes("xml")) ?? files[0];
}

/** XML eingerückt, eine Angabe je Zeile; nicht lesbares XML bleibt, wie es ist. Nur zur Anzeige
 *  (der Browser lädt dabei nichts nach und löst keine externen Entities auf). */
export function formatXml(text: string): string {
  const doc = new DOMParser().parseFromString(text, "application/xml");
  if (doc.getElementsByTagName("parsererror").length > 0) return text;
  const out: string[] = [];
  const walk = (el: Element, depth: number) => {
    const pad = "  ".repeat(depth);
    const attrs = Array.from(el.attributes)
      .map((a) => ` ${a.name}="${a.value}"`)
      .join("");
    const elements = Array.from(el.children);
    const content = (el.textContent ?? "").trim();
    if (elements.length === 0) {
      out.push(content ? `${pad}<${el.tagName}${attrs}>${content}</${el.tagName}>` : `${pad}<${el.tagName}${attrs}/>`);
      return;
    }
    out.push(`${pad}<${el.tagName}${attrs}>`);
    for (const child of elements) walk(child, depth + 1);
    out.push(`${pad}</${el.tagName}>`);
  };
  walk(doc.documentElement, 0);
  return out.join("\n");
}
