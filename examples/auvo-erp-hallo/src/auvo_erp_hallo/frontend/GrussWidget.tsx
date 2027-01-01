import type { WidgetProps } from "@auvo/core";

/** Inhalt des Widgets; Überschrift und Rahmen kommen vom Dashboard. */
export function GrussWidget({ config }: WidgetProps) {
  return <p className="m-0 text-lg">Hallo {String(config.name || "Welt")}!</p>;
}
