import { Landmark, Pencil, Plus, Trash2 } from "lucide-react";
import { type KeyboardEvent, useState } from "react";

import { useCan } from "../../api/auth";
import { ApiError } from "../../api/http";
import { type BankAccount, formatIban, type Party, useBankAccountMutations } from "../../api/parties";
import { useDialog } from "../../components/dialog";
import { Button, ErrorBox, Field, Input, orNull } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

/**
 * Bankverbindungen des Kunden, z. B. zum Zuordnen von Zahlungseingängen im Modul Bank und für
 * Überweisungen an Lieferanten. Speichert sofort (eigene Anfragen); funktioniert deshalb auch
 * innerhalb des Formulars „Bearbeiten“ (kein eigenes `<form>`).
 */
export function BankAccountsCard({ party }: { party: Party }) {
  const canWrite = useCan("parties.write");
  const dialog = useDialog();
  const m = useBankAccountMutations(party.id);
  const [editing, setEditing] = useState<BankAccount | "new" | null>(null);

  return (
    <Card>
      <div id="bankverbindungen" className="flex items-center justify-between scroll-mt-4">
        <CardTitle title="Bankverbindungen" />
        {canWrite && editing === null && (
          <Button variant="ghost" onClick={() => setEditing("new")}>
            <Plus size={15} aria-hidden="true" /> Hinzufügen
          </Button>
        )}
      </div>
      {party.bank_accounts.length === 0 && editing === null && <p className="mb-0 text-muted">Noch keine Bankverbindung.</p>}
      <ErrorBox message={m.remove.error?.message} />
      <ul className="m-0 mt-2 list-none p-0">
        {party.bank_accounts.map((b) =>
          editing !== "new" && editing?.id === b.id ? (
            <li key={b.id} className="border-b border-line-soft py-3 last:border-0">
              <BankAccountForm key={b.id} partyId={party.id} existing={b} onClose={() => setEditing(null)} />
            </li>
          ) : (
            <li key={b.id} className="flex items-start gap-3 border-b border-line-soft py-3 last:border-0">
              <Landmark size={18} className="mt-0.5 text-faint" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <div className="font-mono">{formatIban(b.iban)}</div>
                <div className="text-[12.5px] text-muted">
                  {[b.bic, b.holder, b.note].filter(Boolean).join(" · ") || "ohne weitere Angaben"}
                </div>
              </div>
              {canWrite && (
                <>
                  <Button variant="ghost" aria-label={`Bankverbindung ${formatIban(b.iban)} bearbeiten`} onClick={() => setEditing(b)}>
                    <Pencil size={15} aria-hidden="true" />
                  </Button>
                  <Button
                    variant="ghost"
                    aria-label={`Bankverbindung ${formatIban(b.iban)} löschen`}
                    disabled={m.remove.isPending}
                    onClick={async () => {
                      const ok = await dialog.confirm({
                        title: "Bankverbindung löschen?",
                        message: formatIban(b.iban),
                        confirmLabel: "Löschen",
                        danger: true,
                      });
                      if (ok) m.remove.mutate(b.id);
                    }}
                  >
                    <Trash2 size={15} aria-hidden="true" />
                  </Button>
                </>
              )}
            </li>
          ),
        )}
      </ul>
      {editing === "new" && <BankAccountForm partyId={party.id} existing={null} onClose={() => setEditing(null)} />}
    </Card>
  );
}

function BankAccountForm({ partyId, existing, onClose }: { partyId: string; existing: BankAccount | null; onClose: () => void }) {
  const m = useBankAccountMutations(partyId);
  const [iban, setIban] = useState(existing ? formatIban(existing.iban) : "");
  const [bic, setBic] = useState(existing?.bic ?? "");
  const [holder, setHolder] = useState(existing?.holder ?? "");
  const [note, setNote] = useState(existing?.note ?? "");
  const mutation = existing ? m.update : m.add;
  const err = mutation.error instanceof ApiError ? mutation.error : null;

  function onEnter(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (iban.trim()) void submit();
  }

  async function submit() {
    const body = { iban: iban.trim(), bic: orNull(bic), holder: orNull(holder), note: orNull(note) };
    try {
      if (existing) await m.update.mutateAsync({ id: existing.id, ...body });
      else await m.add.mutateAsync(body);
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    // kein <form>: die Karte steht auch im Formular „Bearbeiten“; Enter speichert nur diese Angaben
    <div
      role="group"
      aria-label={existing ? "Bankverbindung bearbeiten" : "Neue Bankverbindung"}
      className="mt-3 flex flex-col gap-3 border-t border-line-soft pt-3"
    >
      <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
      <Field label="IBAN *" error={err?.fields.iban}>
        {(id) => <Input id={id} value={iban} className="font-mono" autoComplete="off" onChange={(e) => setIban(e.target.value)} onKeyDown={onEnter} />}
      </Field>
      <div className="grid gap-3 grid-cols-[minmax(0,140px)_minmax(0,1fr)]">
        <Field label="BIC" error={err?.fields.bic}>
          {(id) => <Input id={id} value={bic} maxLength={14} onChange={(e) => setBic(e.target.value)} onKeyDown={onEnter} />}
        </Field>
        <Field label="Kontoinhaber" error={err?.fields.holder} hint="falls abweichend vom Kunden">
          {(id) => <Input id={id} value={holder} maxLength={140} onChange={(e) => setHolder(e.target.value)} onKeyDown={onEnter} />}
        </Field>
      </div>
      <Field label="Notiz" error={err?.fields.note}>
        {(id) => <Input id={id} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} onKeyDown={onEnter} />}
      </Field>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="primary" onClick={() => void submit()} disabled={mutation.isPending || !iban.trim()}>
          Speichern
        </Button>
      </div>
    </div>
  );
}
