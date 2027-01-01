import { X } from "lucide-react";

import { Card, CardTitle, ErrorBox, formatDate, IconButton, Link, Select, useCan, useMe } from "@auvo/core";

import { useLinkedMessages, useMessageLinks, usePartyDocuments, useSetLink } from "./api";

const ORDER = "auftraege.order";

/** Mail an einem Auftrag des Kunden ablegen, z. B. die Freigabe eines Entwurfs. */
export function OrderLink({ messageId, partyId }: { messageId: string; partyId: string | null }) {
  const active = useMe().data?.modules.includes("auftraege") ?? false;
  const canOrders = useCan("auftraege.read");
  const canWrite = useCan("posteingang.write");
  const shown = active && canOrders;
  const links = useMessageLinks(shown ? messageId : undefined);
  const docs = usePartyDocuments(shown ? partyId : null);
  const set = useSetLink(messageId);
  if (!shown || (!partyId && !links.data?.length)) return null;
  const linked = links.data ?? [];
  const orders = (docs.data ?? []).filter((d) => d.kind === ORDER && !linked.some((l) => l.id === d.id));
  return (
    <Card>
      <CardTitle title="Auftrag" sub="Die Mail erscheint dort, Antworten kommen von selbst dazu" />
      {linked.map((l) => (
        <div key={l.id} className="mt-2 flex items-center justify-between gap-2">
          <Link to={l.path} className="min-w-0">
            {l.number ?? l.label}
            <span className="text-muted">{l.subtitle ? ` · ${l.subtitle}` : ""}</span>
          </Link>
          {canWrite && (
            <IconButton label={`Von ${l.number ?? l.label} lösen`} onClick={() => set.mutate({ kind: l.kind, id: l.id, on: false })}>
              <X size={15} aria-hidden="true" />
            </IconButton>
          )}
        </div>
      ))}
      {canWrite && orders.length > 0 && (
        <div className="mt-3">
          <Select
            aria-label="An einem Auftrag ablegen"
            value=""
            disabled={set.isPending}
            onChange={(e) => e.target.value && set.mutate({ kind: ORDER, id: e.target.value, on: true })}
          >
            <option value="">An Auftrag ablegen …</option>
            {orders.map((o) => (
              <option key={o.id} value={o.id}>
                {[o.number, o.day && formatDate(o.day), o.subtitle].filter(Boolean).join(" · ")}
              </option>
            ))}
          </Select>
        </div>
      )}
      {docs.data && orders.length === 0 && linked.length === 0 && (
        <p className="mt-2 mb-0 text-muted">Dieser Kunde hat noch keinen Auftrag.</p>
      )}
      <ErrorBox message={set.error?.message ?? docs.error?.message} />
    </Card>
  );
}

/** Karte am Auftrag: die dort abgelegten Mails aus dem eigenen Postfach. */
export function OrderMails({ id }: { id: string }) {
  const { data } = useLinkedMessages(ORDER, id);
  if (!data?.length) return null;
  return (
    <Card>
      <CardTitle title="E-Mails zu diesem Auftrag" sub="Aus deinem Postfach" />
      <ul className="mt-2 mb-0 flex list-none flex-col p-0">
        {data.map((m) => (
          <li key={m.id} className="flex flex-wrap justify-between gap-x-3 border-t border-line-soft py-2 first:border-t-0">
            <Link to={`/posteingang/${m.id}`} className="min-w-0">{m.subject || "(ohne Betreff)"}</Link>
            <span className="text-[12.5px] text-muted">
              {[m.sender_name || m.sender_addr, m.received_at && formatDate(m.received_at)].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
