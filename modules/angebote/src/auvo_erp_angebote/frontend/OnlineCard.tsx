import { Badge, Button, Card, CardTitle, ErrorBox, formatDate, http, useDialog } from "@auvo/core";

import { type Online, type Quote, useAngeboteMutation, useOnline } from "./api";

/** Tab „Online“: Versand ins Kundenportal und Antworten des Kunden. */
export function OnlineCard({ quote, canWrite }: { quote: Quote; canWrite: boolean }) {
  const dialog = useDialog();
  const online = useOnline(quote.id);
  const revoke = useAngeboteMutation(() => http.post<Online>(`/api/angebote/quotes/${quote.id}/online/withdraw`, {}));
  const data = online.data;
  if (!data) return online.error ? <ErrorBox message={online.error.message} /> : null;
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Kundenportal" sub="Der Kunde nimmt das Angebot über den Link in der Mail an oder lehnt es ab." />
      {data.sent_to ? (
        <p className="m-0">
          Link gesendet am {formatDate(data.sent_at)} an {data.sent_to},{" "}
          {data.opened_at ? `geöffnet am ${formatDate(data.opened_at)}` : "noch nicht geöffnet"}
        </p>
      ) : (
        <p className="m-0 text-muted">
          {data.ready ? "Kein Link verschickt. Er lässt sich bei „Senden“ mitschicken." : "Das Kundenportal ist nicht eingerichtet."}
        </p>
      )}
      {data.ready && data.gaps.length > 0 && (
        <p className="m-0 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
          Privatkunden können noch nicht online bestellen. Es fehlt: {data.gaps.join(", ")}.
        </p>
      )}
      {data.answers.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {data.answers.map((a) => (
            <li key={a.answered_at} className="flex flex-col gap-1.5 border-t border-line-soft py-3">
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <Badge tone={a.status === "accepted" ? "good" : "cancelled"}>
                  {a.status === "declined" ? "Abgelehnt" : a.consumer ? "Verbindlich bestellt" : "Angenommen"}
                </Badge>
                {a.name}, {formatDate(a.answered_at)}
              </span>
              {a.comment && <p className="m-0 border-l-2 border-line pl-3 break-words whitespace-pre-line">{a.comment}</p>}
            </li>
          ))}
        </ul>
      )}
      {canWrite && data.sent_to && (
        <div>
          <Button
            variant="ghost"
            disabled={revoke.isPending}
            onClick={async () => {
              const yes = await dialog.confirm({
                title: "Link sperren?",
                message: "Alle verschickten Links zu diesem Angebot öffnen dann nichts mehr.",
                confirmLabel: "Sperren",
                danger: true,
              });
              if (yes) revoke.mutate(undefined);
            }}
          >
            Link sperren
          </Button>
        </div>
      )}
      <ErrorBox message={revoke.error?.message} />
    </Card>
  );
}
