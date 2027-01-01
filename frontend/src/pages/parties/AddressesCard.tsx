import { MapPin, Pencil, Plus, Star, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import { useCan } from "../../api/auth";
import { ApiError } from "../../api/http";
import { type Address, ADDRESS_KIND_LABEL, type AddressKind, type Party, useAddressMutations } from "../../api/parties";
import { Button, ErrorBox, Field, Input, orNull, Select } from "../../components/form";
import { Card, CardTitle, IconButton } from "../../components/ui";

/** Adressen in der Kundenakte: anlegen, bearbeiten, Standard setzen, löschen. */
export function AddressesCard({ party }: { party: Party }) {
  const canWrite = useCan("parties.write");
  const m = useAddressMutations(party.id);
  // null = zu, "new" = neue Adresse, sonst ID der bearbeiteten Adresse
  const [editing, setEditing] = useState<string | null>(null);

  return (
    <Card>
      <div className="flex items-center justify-between">
        <CardTitle title="Adressen" />
        {canWrite && (
          <Button
            variant="ghost"
            onClick={() => setEditing((e) => (e === "new" ? null : "new"))}
            aria-expanded={editing === "new"}
          >
            <Plus size={15} aria-hidden="true" /> Hinzufügen
          </Button>
        )}
      </div>
      <ErrorBox message={m.remove.error?.message ?? m.update.error?.message} />
      {party.addresses.length === 0 && editing !== "new" && <p className="mb-0 text-muted">Noch keine Adresse.</p>}
      <ul className="m-0 mt-2 list-none p-0">
        {party.addresses.map((ad) =>
          editing === ad.id ? (
            <li key={ad.id} className="border-b border-line-soft py-3 last:border-0">
              <AddressForm partyId={party.id} existing={ad} onClose={() => setEditing(null)} />
            </li>
          ) : (
            <li key={ad.id} className="flex items-start gap-3 border-b border-line-soft py-3 last:border-0">
              <MapPin size={18} className="mt-0.5 text-faint" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold text-muted">
                  {ADDRESS_KIND_LABEL[ad.kind]}
                  {ad.is_default && <span className="ml-2 text-accent">Standard</span>}
                </div>
                <div>{ad.street}</div>
                {ad.street2 && <div>{ad.street2}</div>}
                <div>
                  {ad.country !== "DE" && `${ad.country}-`}
                  {ad.postal_code} {ad.city}
                </div>
              </div>
              {canWrite && (
                <IconButton label="Adresse bearbeiten" onClick={() => setEditing(ad.id)}>
                  <Pencil size={15} />
                </IconButton>
              )}
              {canWrite && !ad.is_default && (
                <IconButton label="Als Standard festlegen" onClick={() => m.update.mutate({ id: ad.id, is_default: true })}>
                  <Star size={15} />
                </IconButton>
              )}
              {canWrite && (
                <IconButton
                  label="Adresse löschen"
                  onClick={() => {
                    if (confirm("Adresse wirklich löschen?")) m.remove.mutate(ad.id);
                  }}
                >
                  <Trash2 size={15} />
                </IconButton>
              )}
            </li>
          ),
        )}
      </ul>
      {editing === "new" && (
        <div className="mt-3 border-t border-line-soft pt-3">
          <AddressForm partyId={party.id} onClose={() => setEditing(null)} />
        </div>
      )}
    </Card>
  );
}

function AddressForm({ partyId, existing, onClose }: { partyId: string; existing?: Address; onClose: () => void }) {
  const m = useAddressMutations(partyId);
  const mutation = existing ? m.update : m.add;
  const [a, setA] = useState({
    kind: existing?.kind ?? ("billing" as AddressKind),
    street: existing?.street ?? "",
    street2: existing?.street2 ?? "",
    postal_code: existing?.postal_code ?? "",
    city: existing?.city ?? "",
    country: existing?.country ?? "DE",
  });
  const err = mutation.error instanceof ApiError ? mutation.error : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body = {
      kind: a.kind,
      street: a.street.trim(),
      street2: orNull(a.street2),
      postal_code: a.postal_code.trim(),
      city: a.city.trim(),
      country: a.country.trim().toUpperCase() || "DE",
    };
    try {
      if (existing) await m.update.mutateAsync({ id: existing.id, ...body });
      else await m.add.mutateAsync(body);
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <form
      onSubmit={submit}
      className="flex flex-col gap-3"
      noValidate
      aria-label={existing ? "Adresse bearbeiten" : "Neue Adresse"}
    >
      <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
      <Field label="Art">
        {(id) => (
          <Select id={id} value={a.kind} onChange={(e) => setA({ ...a, kind: e.target.value as AddressKind })}>
            {(Object.keys(ADDRESS_KIND_LABEL) as AddressKind[]).map((k) => (
              <option key={k} value={k}>
                {ADDRESS_KIND_LABEL[k]}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Straße und Hausnummer *" error={err?.fields.street}>
        {(id) => <Input id={id} value={a.street} onChange={(e) => setA({ ...a, street: e.target.value })} />}
      </Field>
      <Field label="Adresszusatz">
        {(id) => <Input id={id} value={a.street2} onChange={(e) => setA({ ...a, street2: e.target.value })} />}
      </Field>
      <div className="grid gap-3 grid-cols-[100px_minmax(0,1fr)_70px]">
        <Field label="PLZ *" error={err?.fields.postal_code}>
          {(id) => <Input id={id} value={a.postal_code} onChange={(e) => setA({ ...a, postal_code: e.target.value })} />}
        </Field>
        <Field label="Ort *" error={err?.fields.city}>
          {(id) => <Input id={id} value={a.city} onChange={(e) => setA({ ...a, city: e.target.value })} />}
        </Field>
        <Field label="Land" error={err?.fields.country}>
          {(id) => <Input id={id} maxLength={2} value={a.country} onChange={(e) => setA({ ...a, country: e.target.value })} />}
        </Field>
      </div>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
        <Button variant="primary" type="submit" disabled={mutation.isPending}>
          Speichern
        </Button>
      </div>
    </form>
  );
}
