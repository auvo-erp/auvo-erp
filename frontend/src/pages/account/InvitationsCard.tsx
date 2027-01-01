import { Check, X } from "lucide-react";

import { useAnswerInvitation, useInvitations } from "../../api/auth";
import { Button, ErrorBox } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

/** Offene Einladungen in weitere Mandanten (nur sichtbar, wenn es welche gibt). */
export function InvitationsCard() {
  const invitations = useInvitations();
  const answer = useAnswerInvitation();
  if (!invitations.data?.length) return null;

  return (
    <Card className="flex flex-col gap-3 border-accent lg:col-span-2">
      <CardTitle
        title="Einladungen"
        sub="Nach dem Annehmen kannst du oben über den Mandantenwechsel dorthin wechseln."
      />
      <ErrorBox message={answer.error?.message} />
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {invitations.data.map((i) => (
          <li key={i.tenant_id} className="flex flex-wrap items-center justify-between gap-3 border border-line bg-head p-3">
            <div>
              <div className="font-semibold">{i.tenant_name}</div>
              <div className="text-[12.5px] text-muted">
                {i.invited_by ? `Eingeladen von ${i.invited_by}, ` : ""}gültig bis{" "}
                {new Date(i.expires_at).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}
              </div>
            </div>
            <div className="flex gap-2">
              <Button
                variant="ghost"
                disabled={answer.isPending}
                onClick={() =>
                  confirm(`Einladung zu ${i.tenant_name} ablehnen?`) && answer.mutate({ tenantId: i.tenant_id, accept: false })
                }
              >
                <X size={15} aria-hidden="true" /> Ablehnen
              </Button>
              <Button
                variant="primary"
                disabled={answer.isPending}
                onClick={() => answer.mutate({ tenantId: i.tenant_id, accept: true })}
              >
                <Check size={15} aria-hidden="true" /> Annehmen
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
