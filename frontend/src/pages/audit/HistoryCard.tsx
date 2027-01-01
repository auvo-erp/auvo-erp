import { useState } from "react";

import { useAudit } from "../../api/audit";
import { useCan } from "../../api/auth";
import { Button } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { AuditEntries } from "./AuditEntries";

/** Verlauf eines Datensatzes (nur mit Recht „Protokoll ansehen“). */
export function HistoryCard({ entityType, entityId, className = "" }: { entityType: string; entityId: string; className?: string }) {
  const allowed = useCan("audit.view");
  const [limit, setLimit] = useState(10);
  const log = useAudit({ entity_type: entityType, entity_id: entityId, limit }, allowed);
  if (!allowed) return null;
  return (
    <Card className={className}>
      <CardTitle title="Verlauf" sub="Wer hat wann was geändert" />
      <div className="mt-2">
        {log.isLoading && <p className="m-0 text-muted">Lädt …</p>}
        {log.isError && <p className="m-0 text-warn-text">{log.error.message}</p>}
        {log.data && <AuditEntries items={log.data.items} compact />}
      </div>
      {log.data && log.data.total > log.data.items.length && (
        <Button variant="ghost" onClick={() => setLimit((l) => l + 20)}>
          Ältere anzeigen
        </Button>
      )}
    </Card>
  );
}
