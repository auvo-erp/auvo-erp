import { ChevronLeft, ChevronRight, RotateCw, X } from "lucide-react";
import { useEffect, useState } from "react";

import {
  type MailStatus,
  type OutboxItem,
  STATUS_LABEL,
  useOutbox,
  useOutboxAction,
  useOutboxMail,
} from "../../api/mail";
import { Button, ErrorBox, Field, Input, Select } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

const PAGE = 50;

const fmt = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–";

export function MailStatusPill({ status }: { status: MailStatus }) {
  const cls = {
    queued: "border-accent text-accent bg-accent-bg",
    sending: "border-accent text-accent bg-accent-bg",
    sent: "border-good text-good-text bg-good-bg",
    failed: "border-warn text-warn-text bg-warn-bg",
    cancelled: "border-line text-muted",
  }[status];
  return (
    <span className={`whitespace-nowrap border px-2 py-0.5 text-[11px] font-semibold ${cls}`}>
      {STATUS_LABEL[status]}
    </span>
  );
}

export function MailOutbox() {
  const [status, setStatus] = useState<MailStatus | "">("");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const list = useOutbox({ status: status || undefined, q: q || undefined, limit: PAGE, offset });

  useEffect(() => {
    const t = setTimeout(() => {
      setQ(search.trim());
      setOffset(0);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const total = list.data?.total ?? 0;
  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-wrap items-start gap-3">
        <div className="w-[200px]">
          <Field label="Status">
            {(id) => (
              <Select
                id={id}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value as MailStatus | "");
                  setOffset(0);
                }}
              >
                <option value="">Alle</option>
                {(Object.keys(STATUS_LABEL) as MailStatus[]).map((s) => (
                  <option key={s} value={s}>
                    {STATUS_LABEL[s]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <div className="min-w-[240px] flex-1">
          <Field label="Suche" hint="In Betreff und Empfänger">
            {(id) => <Input id={id} type="search" value={search} onChange={(e) => setSearch(e.target.value)} />}
          </Field>
        </div>
      </Card>

      {open && <MailDetail id={open} onClose={() => setOpen(null)} />}

      <Card>
        {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
        {list.isError && <ErrorBox message={list.error.message} />}
        {list.data?.items.length === 0 && <p className="m-0 text-muted">Keine Mails.</p>}
        {!!list.data?.items.length && (
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="text-[12px] text-muted">
                <th className="py-2 pr-3 font-semibold">Erstellt</th>
                <th className="py-2 pr-3 font-semibold">An</th>
                <th className="py-2 pr-3 font-semibold">Betreff</th>
                <th className="py-2 font-semibold">Status</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((m) => (
                <Row key={m.id} mail={m} onOpen={() => setOpen(m.id)} />
              ))}
            </tbody>
          </table>
        )}
        {total > PAGE && (
          <div className="mt-3 flex items-center justify-between gap-2">
            <span className="text-[12.5px] text-muted">
              {offset + 1}–{Math.min(offset + PAGE, total)} von {total}
            </span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                <ChevronLeft size={15} aria-hidden="true" /> Neuere
              </Button>
              <Button variant="ghost" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
                Ältere <ChevronRight size={15} aria-hidden="true" />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

function Row({ mail: m, onOpen }: { mail: OutboxItem; onOpen: () => void }) {
  return (
    <tr className="border-t border-line-soft align-top">
      <td className="whitespace-nowrap py-2 pr-3 text-muted">{fmt(m.created_at)}</td>
      <td className="py-2 pr-3 break-all">{m.to_addrs.join(", ")}</td>
      <td className="py-2 pr-3">
        <button type="button" onClick={onOpen} className="text-left text-blue hover:underline">
          {m.subject}
        </button>
        {m.last_error && <div className="mt-0.5 text-[12px] text-warn-text">{m.last_error}</div>}
      </td>
      <td className="py-2">
        <MailStatusPill status={m.status} />
      </td>
    </tr>
  );
}

function MailDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const mail = useOutboxMail(id);
  const action = useOutboxAction();
  const m = mail.data;

  return (
    <Card className="flex flex-col gap-3">
      <div className="flex items-start justify-between gap-3">
        <CardTitle title={m?.subject ?? "Mail"} sub={m ? `Erstellt ${fmt(m.created_at)}` : undefined} />
        <Button variant="ghost" aria-label="Mail schließen" onClick={onClose}>
          <X size={15} aria-hidden="true" />
        </Button>
      </div>
      {mail.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      <ErrorBox message={mail.error?.message ?? action.error?.message} />
      {m && (
        <>
          <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
            <dt className="text-muted">Status</dt>
            <dd className="m-0">
              <MailStatusPill status={m.status} />
              {m.attempts > 0 && <span className="ml-2 text-muted">{m.attempts} Versuch(e)</span>}
            </dd>
            <dt className="text-muted">Von</dt>
            <dd className="m-0">{m.from_address ?? "–"}</dd>
            <dt className="text-muted">An</dt>
            <dd className="m-0 break-all">{m.to_addrs.join(", ")}</dd>
            {m.cc_addrs.length > 0 && (
              <>
                <dt className="text-muted">Kopie</dt>
                <dd className="m-0 break-all">{m.cc_addrs.join(", ")}</dd>
              </>
            )}
            {m.bcc_addrs.length > 0 && (
              <>
                <dt className="text-muted">Blindkopie</dt>
                <dd className="m-0 break-all">{m.bcc_addrs.join(", ")}</dd>
              </>
            )}
            <dt className="text-muted">Art</dt>
            <dd className="m-0">{m.kind === "external" ? "Extern (6 Jahre aufbewahrt)" : "Intern (12 Monate aufbewahrt)"}</dd>
            {m.sent_at && (
              <>
                <dt className="text-muted">Gesendet</dt>
                <dd className="m-0">{fmt(m.sent_at)}</dd>
              </>
            )}
            {m.status === "queued" && m.attempts > 0 && (
              <>
                <dt className="text-muted">Nächster Versuch</dt>
                <dd className="m-0">{fmt(m.send_after)}</dd>
              </>
            )}
            {m.last_error && (
              <>
                <dt className="text-muted">Fehler</dt>
                <dd className="m-0 text-warn-text">{m.last_error}</dd>
              </>
            )}
          </dl>
          <pre className="m-0 max-h-[360px] overflow-auto whitespace-pre-wrap border border-line bg-head p-3.5 font-sans text-[13px]">
            {m.body_text}
          </pre>
          <div className="flex justify-end gap-2">
            {m.status === "queued" && (
              <Button variant="ghost" disabled={action.isPending} onClick={() => action.mutate({ id, action: "cancel" })}>
                <X size={15} aria-hidden="true" /> Abbrechen
              </Button>
            )}
            {(m.status === "failed" || m.status === "cancelled") && (
              <Button variant="secondary" disabled={action.isPending} onClick={() => action.mutate({ id, action: "retry" })}>
                <RotateCw size={15} aria-hidden="true" /> Erneut senden
              </Button>
            )}
          </div>
        </>
      )}
    </Card>
  );
}
