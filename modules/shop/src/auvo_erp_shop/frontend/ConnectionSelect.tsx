import { Field, Select, useListParams } from "@auvo/core";

import { useConnections } from "./api";

/** Gewählte Verbindung aus der Adresse (?verbindung=…), sonst die erste. */
export function useConnectionParam() {
  const list = useListParams();
  const connections = useConnections();
  const id = list.get("verbindung") ?? connections.data?.[0]?.id;
  return { list, connections, id, connection: connections.data?.find((c) => c.id === id) };
}

/** Auswahl der Verbindung, nur bei mehreren Verbindungen sichtbar. */
export function ConnectionSelect() {
  const { list, connections, id } = useConnectionParam();
  if (!connections.data || connections.data.length < 2) return null;
  return (
    <Field label="Verbindung" className="w-[220px]">
      {(fieldId) => (
        <Select id={fieldId} value={id ?? ""} onChange={(e) => list.set({ verbindung: e.target.value, kategorie: null })}>
          {connections.data.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}
