import { Paperclip } from "lucide-react";
import { useState } from "react";

import { Button, Card, CardTitle, ErrorBox, formatDate, http, Link, Select } from "@auvo/core";

import { FILE_KINDS, type FileKind, fileSize, type MailFiles, useAuftraegeMutation, useMailFiles } from "./api";

/** Karte an einer Mail im Posteingang: Anhänge an einen Auftrag des Kunden hängen. */
export function InboxFilesCard({ id }: { id: string }) {
  const { data } = useMailFiles(id);
  const [chosen, setChosen] = useState("");
  const [kind, setKind] = useState<FileKind>("print");
  const take = useAuftraegeMutation((attachment: string) =>
    http.post<MailFiles>(`/api/auftraege/inbox/${id}`, { attachment_id: attachment, order_id: orderId, kind }),
  );
  if (!data?.files.length || !data.orders.length) return null;
  const orderId = chosen || (data.orders[0]?.id ?? "");
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Dateien zum Auftrag" sub="Als Kopie, die Mail bleibt unverändert" />
      <Select aria-label="Auftrag" value={orderId} onChange={(e) => setChosen(e.target.value)}>
        {data.orders.map((o) => (
          <option key={o.id} value={o.id}>
            {[o.number ?? "Entwurf", formatDate(o.order_date), o.subject].filter(Boolean).join(" · ")}
          </option>
        ))}
      </Select>
      <Select aria-label="Art der Dateien" value={kind} onChange={(e) => setKind(e.target.value as FileKind)}>
        {FILE_KINDS.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </Select>
      <ul className="m-0 flex list-none flex-col p-0">
        {data.files.map((f) => (
          <li key={f.attachment_id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft py-2.5">
            <span className="min-w-0 break-all">
              {f.filename} <span className="text-[12px] text-muted">{fileSize(f.size)}</span>
            </span>
            {f.order_ids.includes(orderId) ? (
              <Link to={`/auftraege/${orderId}?tab=files`} className="text-[13px] text-accent underline">
                Hängt am Auftrag
              </Link>
            ) : (
              <Button aria-label={`${f.filename} an den Auftrag hängen`} disabled={take.isPending} onClick={() => take.mutate(f.attachment_id)}>
                <Paperclip size={15} aria-hidden="true" /> Anhängen
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorBox message={take.error?.message} />
    </Card>
  );
}
