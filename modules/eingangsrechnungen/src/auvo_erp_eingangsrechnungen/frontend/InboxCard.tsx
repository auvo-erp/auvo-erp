import { FileInput } from "lucide-react";

import { Button, Card, CardTitle, ErrorBox, formatMoney, Link, useCan } from "@auvo/core";

import { canTakeOver, type InboxFile, invoiceLink, statusLabel, useInboxFiles, useTakeOver } from "./importApi";

/** Karte an einer Mail im Posteingang: PDF- und XML-Anhänge als Eingangsrechnung übernehmen. */
export function InboxCard({ id }: { id: string }) {
  const files = useInboxFiles(id);
  const take = useTakeOver(id);
  const canImport = useCan("eingangsrechnungen.import.write");
  const canDraft = useCan("eingangsrechnungen.write");
  if (!files.data?.length) return files.isError ? <ErrorBox message={files.error.message} /> : null;
  return (
    <Card>
      <CardTitle title="Eingangsrechnung" sub="Wird als Entwurf angelegt, gebucht wird erst nach deiner Prüfung" />
      <ul className="mt-2 mb-0 flex list-none flex-col p-0">
        {files.data.map((f) => (
          <li key={f.attachment_id} className="flex flex-col items-start gap-1.5 border-t border-line-soft py-3 first:border-t-0">
            <span className="break-all">
              {f.filename}
              {f.also.length > 0 && <span className="text-[12px] text-muted"> mit {f.also.join(", ")}</span>}
            </span>
            <State file={f} />
            {canImport && canDraft && canTakeOver(f) && (
              <Button
                aria-label={`${f.filename} als Eingangsrechnung übernehmen`}
                disabled={take.isPending}
                onClick={() => take.mutate(f.attachment_id)}
              >
                <FileInput size={15} aria-hidden="true" />
                {take.isPending && take.variables === f.attachment_id ? "Wird eingelesen …" : "Als Eingangsrechnung übernehmen"}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorBox message={take.error?.message} />
    </Card>
  );
}

function State({ file: f }: { file: InboxFile }) {
  if (f.invoice_id)
    return (
      <Link to={`/eingangsrechnungen/${f.invoice_id}`} className="text-[13px] text-accent underline">
        {f.invoice_number ? `Gehört schon zu Beleg ${f.invoice_number}` : "Gehört schon zu einem Entwurf"}
      </Link>
    );
  const x = f.entry;
  if (!x) return null;
  const link = invoiceLink(x);
  const open = x.status !== "imported";
  const facts = [x.supplier_name, x.invoice_number && `Nr. ${x.invoice_number}`, x.total_gross && formatMoney(x.total_gross)];
  return (
    <div aria-live="polite" className="flex flex-col gap-1 text-[13px]">
      <span className={`font-semibold ${open ? "text-warn-text" : x.invoice_state === "deleted" || x.invoice_state === "cancelled" ? "text-muted" : "text-good-text"}`}>
        {x.status === "duplicate" ? "Gibt es schon" : statusLabel(x)}
      </span>
      {facts.some(Boolean) && <span>{facts.filter(Boolean).join(" · ")}</span>}
      {x.message && <span className="text-muted">{x.message}</span>}
      <span className="flex flex-wrap gap-x-3">
        {link && <Link to={link.to} className="text-accent underline">{link.label}</Link>}
        {open && <Link to={`/eingangsrechnungen/import?q=${encodeURIComponent(x.filename)}`} className="text-accent underline">Im Rechnungsimport klären</Link>}
      </span>
    </div>
  );
}
