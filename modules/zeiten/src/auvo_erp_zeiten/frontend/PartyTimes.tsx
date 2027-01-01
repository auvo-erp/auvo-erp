import { Card, CardTitle } from "@auvo/core";

import { useEntries } from "./api";
import { EntryList } from "./EntryList";
import { formatMinutes } from "./time";

const SHOWN = 5;

/** Karte in der Kundenakte: Stunden gesamt und die letzten Einträge; ohne Zeiten nichts. */
export function PartyTimes({ partyId }: { partyId: string }) {
  const { data } = useEntries({ party_id: partyId, limit: SHOWN });
  if (!data?.total) return null;
  return (
    <Card>
      <CardTitle
        title="Zeiten"
        sub={`zusammen ${formatMinutes(data.minutes)}${data.total > SHOWN ? `, die letzten ${SHOWN} von ${data.total} Einträgen` : ""}`}
      />
      <div className="mt-3">
        <EntryList entries={data.entries} hideContext="party" />
      </div>
    </Card>
  );
}
