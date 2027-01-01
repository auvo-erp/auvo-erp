import { ArrowDownLeft, ArrowUpRight, Download, FileText, Mail, Paperclip } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { useCan } from "../../api/auth";
import { type CorrespondenceItem, useCorrespondence } from "../../api/correspondence";
import { saveBlob } from "../../api/http";
import { letterPdf } from "../../api/letters";
import type { MailStatus } from "../../api/mail";
import { attachmentUrl, usePartyMail } from "../../api/partyMail";
import { Button, ErrorBox } from "../../components/form";
import { SearchBar } from "../../components/listing";
import { Card, CardTitle } from "../../components/ui";
import { MailStatusPill } from "../mail/MailOutbox";
import { formatSize } from "./PartyMailCompose";

const PAGE = 50;
const fmt = (iso: string) => new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
const fmtDay = (iso: string) => new Date(iso).toLocaleDateString("de-DE");

/** Briefe und Mails in beide Richtungen, neueste zuerst. Mails aus einem Postfach sieht nur, wem es gehört. */
export function CorrespondenceCard({ partyId }: { partyId: string }) {
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const { data, isLoading, error, isFetching } = useCorrespondence(partyId, q, limit);
  const [failed, setFailed] = useState<string | null>(null);

  async function download(item: CorrespondenceItem) {
    setFailed(null);
    try {
      saveBlob(await letterPdf(partyId, item.id), `${item.title}.pdf`);
    } catch (err) {
      setFailed(err instanceof Error ? err.message : "Download fehlgeschlagen");
    }
  }

  return (
    <Card>
      <CardTitle title="Schriftverkehr" sub="Briefe und E-Mails, die neuesten zuerst" />
      <div className="mt-3">
        <SearchBar
          key={partyId}
          value={q}
          onSearch={(value) => {
            setQ(value);
            setLimit(PAGE);
          }}
          label="Schriftverkehr durchsuchen"
          placeholder="Betreff, Text oder Adresse"
        />
      </div>
      {isLoading && <p className="mb-0 text-muted">Lädt …</p>}
      <ErrorBox message={error?.message ?? failed} />
      {data?.items.length === 0 && (
        <p className="mb-0 text-muted">{q ? "Nichts gefunden." : "Noch keine Briefe und E-Mails."}</p>
      )}
      {!!data?.items.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {data.items.map((item) => (
            <Row key={`${item.kind}-${item.id}`} partyId={partyId} item={item} onDownload={() => void download(item)} />
          ))}
        </ul>
      )}
      {data?.more && (
        <div className="mt-3">
          <Button onClick={() => setLimit((n) => n + PAGE)} disabled={isFetching}>
            {isFetching ? "Lädt …" : "Ältere anzeigen"}
          </Button>
        </div>
      )}
    </Card>
  );
}

function Row({ partyId, item, onDownload }: { partyId: string; item: CorrespondenceItem; onDownload: () => void }) {
  const canMail = useCan("parties.mail");
  const [open, setOpen] = useState(false);
  const letter = item.kind === "letter";
  const Icon = letter ? FileText : item.direction === "in" ? ArrowDownLeft : ArrowUpRight;
  const title = "min-w-0 flex-1 basis-[120px] text-left font-semibold text-text break-words";
  return (
    <li className="border-t border-line-soft py-2.5 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Icon size={15} aria-hidden="true" className={`shrink-0 ${item.direction === "in" ? "text-blue" : "text-muted"}`} />
        {item.path ? (
          <Link to={item.path} className={`${title} no-underline hover:underline`}>{item.title}</Link>
        ) : letter ? (
          <span className={title}>{item.title}</span>
        ) : (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className={title}>
            {item.title}
          </button>
        )}
        {item.attachments > 0 && (
          <span className="inline-flex items-center gap-1 text-[12px] text-muted">
            <Paperclip size={13} aria-hidden="true" />
            {item.attachments}
            <span className="sr-only">{item.attachments === 1 ? "Anhang" : "Anhänge"}</span>
          </span>
        )}
        {item.status && <MailStatusPill status={item.status as MailStatus} />}
        {letter && (
          <Button variant="ghost" aria-label={`Brief „${item.title}“ herunterladen`} onClick={onDownload}>
            <Download size={15} aria-hidden="true" />
          </Button>
        )}
        {letter && canMail && (
          <Link
            to={`/kunden/${partyId}/mail?brief=${item.id}`}
            aria-label={`Brief „${item.title}“ per Mail senden`}
            className="inline-flex items-center gap-1 px-2 py-1 text-[13px] text-blue hover:bg-head"
          >
            <Mail size={15} aria-hidden="true" /> Per Mail
          </Link>
        )}
        <span className="w-full pl-[27px] text-[12px] text-muted">
          {[
            letter ? `Brief vom ${fmtDay(item.at)}` : fmt(item.at),
            item.who && `${item.direction === "in" ? "von" : "an"} ${item.who}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      {item.error && <div className="pl-[27px] text-[12px] text-warn-text">{item.error}</div>}
      {open && <MailBody partyId={partyId} mailId={item.id} />}
    </li>
  );
}

function MailBody({ partyId, mailId }: { partyId: string; mailId: string }) {
  const mail = usePartyMail(partyId, mailId);
  if (mail.isLoading) return <p className="mb-0 pl-[27px] text-muted">Lädt …</p>;
  if (!mail.data) return <ErrorBox message={mail.error?.message} />;
  const m = mail.data;
  return (
    <div className="mt-2 flex flex-col gap-2 pl-[27px]">
      <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[12.5px]">
        <dt className="text-muted">Von</dt>
        <dd className="m-0">{m.from_address ?? "–"}</dd>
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
        {m.sent_at && (
          <>
            <dt className="text-muted">Gesendet</dt>
            <dd className="m-0">{fmt(m.sent_at)}</dd>
          </>
        )}
      </dl>
      <pre className="m-0 max-h-[320px] overflow-auto whitespace-pre-wrap border border-line bg-head p-3 font-sans text-[13px]">
        {m.body_text}
      </pre>
      {m.files.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {m.files.map((f) => (
            <li key={f.id}>
              <a href={attachmentUrl(partyId, m.id, f.id)} download={f.filename} className="text-blue">
                <Paperclip size={13} aria-hidden="true" className="mr-1 inline" />
                {f.filename}
              </a>{" "}
              <span className="text-[12px] text-muted">({formatSize(f.size)})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
