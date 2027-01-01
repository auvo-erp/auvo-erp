import { Card, Link, useMe } from "@auvo/core";

import { useShortages } from "./api";

/** Materialmangel über alle offenen Aufträge: was in welcher Menge nachzubestellen ist. */
export function ShortagesPage() {
  const { data, isLoading, error } = useShortages();
  const purchasing = useMe().data?.modules.includes("bestellungen") ?? false; // Modul Bestellungen (seit 0.72)
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Materialmangel</h1>
        <p className="mt-1 mb-0 text-muted">Bedarf aller offenen Produktionsaufträge gegen den verfügbaren Bestand.</p>
        {purchasing && (
          <p className="mt-2 mb-0">
            <Link to="/bestellungen/bedarf">Daraus Bestellungen machen</Link>
          </p>
        )}
      </div>
      <Card className="overflow-x-auto p-0">
        {isLoading && <p className="m-5 text-muted">Lädt …</p>}
        {error && <p className="m-5 text-warn-text">{error.message}</p>}
        {data && data.length === 0 && <p className="m-5 text-muted">Kein Materialmangel — alle Aufträge sind abgedeckt.</p>}
        {data && data.length > 0 && (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="px-4 py-2.5 font-medium">Artikel</th>
                <th className="px-4 py-2.5 font-medium">Bedarf</th>
                <th className="px-4 py-2.5 font-medium">Verfügbar</th>
                <th className="px-4 py-2.5 font-medium">Nachbestellen</th>
              </tr>
            </thead>
            <tbody>
              {data.map((s) => (
                <tr key={s.item_id} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5">{s.name} ({s.number})</td>
                  <td className="px-4 py-2.5 tabular-nums">{s.required} {s.unit ?? ""}</td>
                  <td className="px-4 py-2.5 tabular-nums">{s.available}</td>
                  <td className="px-4 py-2.5 font-semibold tabular-nums text-warn-text">{s.missing} {s.unit ?? ""} nachbestellen</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
