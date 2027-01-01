import {
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  formatDate,
  http,
  useCan,
  useMutation,
  useQuery,
  useQueryClient,
} from "@auvo/core";

export type Access = {
  party_id: string;
  contact_id: string | null;
  name: string;
  email: string | null;
  enabled: boolean;
  invited_at: string | null;
  last_login_at: string | null;
};
export type PartyAccess = { ready: boolean; people: Access[] };

/** Karte in der Kundenakte: wer sich im Kundenportal anmelden darf. */
export function AccessCard({ partyId }: { partyId: string }) {
  const canWrite = useCan("portal.write");
  const client = useQueryClient();
  const key = ["portal", "access", partyId];
  const base = `/api/portal/parties/${partyId}/access`;
  const data = useQuery({ queryKey: key, queryFn: () => http.get<PartyAccess>(base) });
  const done = { onSuccess: () => client.invalidateQueries({ queryKey: ["portal"] }) };
  const toggle = useMutation({
    mutationFn: (p: Access) => http.put<PartyAccess>(base, { contact_id: p.contact_id, enabled: !p.enabled }),
    ...done,
  });
  const invite = useMutation({
    mutationFn: (p: Access) => http.post<PartyAccess>(`${base}/invite`, { contact_id: p.contact_id }),
    ...done,
  });
  const busy = toggle.isPending || invite.isPending;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Kundenportal" sub="Freigeschaltete Personen sehen alle Angebote, Aufträge, Freigaben und Rechnungen dieses Kunden." />
      {data.data && !data.data.ready && <p className="m-0 text-muted">Das Kundenportal ist noch nicht eingerichtet.</p>}
      <ul className="m-0 flex list-none flex-col p-0">
        {data.data?.people.map((p) => (
          <li key={p.contact_id ?? "general"} className="flex flex-wrap items-center gap-3 border-t border-line-soft py-2.5 first:border-t-0">
            <div className="min-w-0 flex-[1_1_240px]">
              <Checkbox label={p.name} checked={p.enabled} disabled={!canWrite || busy || (!p.email && !p.enabled)} onChange={() => toggle.mutate(p)} />
              <span className="block text-[12.5px] break-words text-muted">
                {[
                  p.email ?? "keine E-Mail-Adresse",
                  p.invited_at && `eingeladen am ${formatDate(p.invited_at)}`,
                  p.last_login_at && `zuletzt angemeldet am ${formatDate(p.last_login_at)}`,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </div>
            {canWrite && p.enabled && p.email && data.data?.ready && (
              <Button variant="ghost" disabled={busy} onClick={() => invite.mutate(p)}>
                {p.invited_at ? "Erneut einladen" : "Einladung senden"}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorBox message={data.error?.message ?? toggle.error?.message ?? invite.error?.message} />
    </Card>
  );
}
