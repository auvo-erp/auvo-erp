import { Mail } from "lucide-react";

import { Button, useNavigate } from "@auvo/core";

/** Knopf in der Kopfzeile der Kundenakte neben „E-Mail schreiben“: neue Mail aus dem eigenen Postfach. */
export function PartyNewMailButton({ partyId }: { partyId: string }) {
  const navigate = useNavigate();
  return (
    <Button variant="secondary" onClick={() => navigate(`/posteingang/neu?party_id=${partyId}`)}>
      <Mail size={15} aria-hidden="true" /> Neue Mail
    </Button>
  );
}
