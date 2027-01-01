import { Download, FileUp, Trash2 } from "lucide-react";
import { useState } from "react";

import { ApiError, Card, CardTitle, ErrorBox, formatDate, http, IconButton, saveBlob, Select, useCan, useDialog } from "@auvo/core";

import { type Invoice, MAX_PROOF_MB, type Proof, PROOF_LABEL, type ProofKind, uploadProof, useRechnungenMutation } from "./api";

const HINT = {
  eu: "Die Lieferung ist nur steuerfrei, wenn du belegen kannst, dass die Ware im anderen EU-Land angekommen ist: Gelangensbestätigung des Kunden oder z. B. Versendungsprotokoll mit Zahlungsbeleg.",
  export: "Die Lieferung ist nur steuerfrei, wenn du die Ausfuhr belegen kannst: Ausgangsvermerk des Zolls oder bei kleinen Sendungen der Beleg der Post.",
};

/** Nachweise für steuerfreie Lieferungen (seit 0.98). */
export function ProofsCard({ invoice }: { invoice: Invoice }) {
  const canWrite = useCan("rechnungen.write");
  const dialog = useDialog();
  const [kind, setKind] = useState<ProofKind>(invoice.tax_case === "export" ? "export" : "entry");
  const [message, setMessage] = useState<string | null>(null);
  const add = useRechnungenMutation((file: File) => uploadProof(invoice.id, file, kind));
  const remove = useRechnungenMutation((id: string) => http.del(`/api/rechnungen/proofs/${id}`));
  if (!invoice.proof_needed && invoice.proofs.length === 0) return null;

  async function run(fn: () => Promise<unknown>) {
    setMessage(null);
    try {
      await fn();
    } catch (err) {
      setMessage(err instanceof ApiError ? (err.fields.file ?? err.message) : "Das hat nicht geklappt, bitte noch einmal versuchen.");
    }
  }

  async function upload(file: File) {
    if (file.size > MAX_PROOF_MB * 1024 * 1024) throw new ApiError(422, `Datei höchstens ${MAX_PROOF_MB} MB`);
    await add.mutateAsync(file);
  }

  async function drop(p: Proof) {
    const ok = await dialog.confirm({ title: `Nachweis „${p.filename}“ löschen?`, confirmLabel: "Löschen", danger: true });
    if (ok) await remove.mutateAsync(p.id);
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Nachweis der steuerfreien Lieferung"
        sub={invoice.proofs.length ? undefined : "Fehlt noch"}
      />
      {invoice.proof_needed && <p className="m-0 text-[13px] text-muted">{HINT[invoice.tax_case === "export" ? "export" : "eu"]}</p>}
      {invoice.proofs.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {invoice.proofs.map((p) => (
            <li key={p.id} className="flex items-center gap-3 border-t border-line-soft py-2 first:border-t-0">
              <div className="min-w-0 flex-1">
                <span className="font-semibold break-all">{p.filename}</span>
                <span className="block text-[12.5px] text-muted">
                  {PROOF_LABEL[p.kind]} · {formatDate(p.created_at)}
                </span>
              </div>
              <IconButton
                label={`${p.filename} herunterladen`}
                onClick={() => void run(async () => saveBlob(await http.blob(`/api/rechnungen/proofs/${p.id}/content`), p.filename))}
              >
                <Download size={15} aria-hidden="true" />
              </IconButton>
              {canWrite && (
                <IconButton label={`${p.filename} löschen`} onClick={() => void run(() => drop(p))}>
                  <Trash2 size={15} aria-hidden="true" />
                </IconButton>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        <div className="flex flex-wrap items-center gap-3">
          <div className="w-60">
            <Select aria-label="Art des Nachweises" value={kind} onChange={(e) => setKind(e.target.value as ProofKind)}>
              {(Object.keys(PROOF_LABEL) as ProofKind[]).map((k) => (
                <option key={k} value={k}>
                  {PROOF_LABEL[k]}
                </option>
              ))}
            </Select>
          </div>
          <label className="inline-flex cursor-pointer items-center justify-center gap-1.5 border border-info-line bg-info-bg px-3.5 py-2 text-[13px] font-semibold text-blue hover:bg-info-hover has-disabled:opacity-50 has-focus-visible:outline-2 has-focus-visible:outline-accent">
            <FileUp size={15} aria-hidden="true" /> {add.isPending ? "Lädt hoch …" : "Datei wählen"}
            <input
              type="file"
              className="sr-only"
              disabled={add.isPending}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void run(() => upload(file));
              }}
            />
          </label>
          <span className="text-[12.5px] text-muted">bis {MAX_PROOF_MB} MB</span>
        </div>
      )}
      <ErrorBox message={message} />
    </Card>
  );
}
