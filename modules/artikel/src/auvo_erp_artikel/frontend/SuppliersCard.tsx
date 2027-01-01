import { Trash2, X } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  FieldAction,
  formatDate,
  formatMoney,
  http,
  IconButton,
  Input,
  Link,
} from "@auvo/core";

import { type Item, type SupplierItem, useArtikelMutation, useSupplierItems, useSupplierSearch } from "./api";

/**
 * Lieferanten des Artikels: Artikelnummer beim Lieferanten (daran erkennen Eingangsrechnungen
 * die Position) und zuletzt gezahlter Preis. Beides lernt das System auch beim Buchen.
 */
export function SuppliersCard({ item, readOnly }: { item: Item; readOnly: boolean }) {
  const rows = useSupplierItems(item.id);
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        title="Lieferanten"
        sub="Artikelnummer beim Lieferanten und zuletzt gezahlter Nettopreis. Eingangsrechnungen erkennen den Artikel an der Nummer und tragen beides beim Buchen selbst ein."
      />
      {rows.error && <ErrorBox message={rows.error.message} />}
      {rows.data?.length === 0 && <p className="m-0 text-muted">Noch kein Lieferant.</p>}
      {rows.data && rows.data.length > 0 && (
        <table className="w-full text-left">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Lieferant</th>
              <th className="pb-1 font-medium">Artikelnummer</th>
              <th className="pb-1 text-right font-medium">Letzter Preis netto</th>
              {!readOnly && <th className="pb-1" aria-label="Aktionen" />}
            </tr>
          </thead>
          <tbody>
            {rows.data.map((r) => (
              <SupplierRow key={`${r.id}-${r.supplier_number ?? ""}`} row={r} readOnly={readOnly} />
            ))}
          </tbody>
        </table>
      )}
      {!readOnly && <AddSupplier item={item} />}
    </Card>
  );
}

function SupplierRow({ row, readOnly }: { row: SupplierItem; readOnly: boolean }) {
  const [number, setNumber] = useState(row.supplier_number ?? "");
  const [error, setError] = useState<string | null>(null);
  const save = useArtikelMutation((value: string) =>
    http.patch<SupplierItem>(`/api/artikel/supplier-items/${row.id}`, { supplier_number: value }),
  );
  const remove = useArtikelMutation(() => http.del(`/api/artikel/supplier-items/${row.id}`));
  const changed = number.trim() !== (row.supplier_number ?? "");

  async function submit() {
    setError(null);
    try {
      await save.mutateAsync(number);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <tr className="border-t border-line-soft align-top">
      <td className="py-2 pr-3">
        <Link to={`/kunden/${row.party_id}`}>{row.party_name || "Unbekannter Partner"}</Link>
        <div className="font-mono text-[12px] text-muted">{row.party_number}</div>
      </td>
      <td className="py-2 pr-3">
        {readOnly ? (
          (row.supplier_number ?? <span className="text-muted">–</span>)
        ) : (
          <div className="flex items-start gap-2">
            <Input
              aria-label={`Artikelnummer bei ${row.party_name}`}
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              maxLength={60}
              aria-invalid={error ? true : undefined}
            />
            {changed && (
              <Button onClick={submit} disabled={save.isPending}>
                Speichern
              </Button>
            )}
          </div>
        )}
        {error && <p className="m-0 mt-1 text-[12px] text-warn-text">{error}</p>}
      </td>
      <td className="py-2 pr-3 text-right">
        {row.last_price_net ? formatMoney(row.last_price_net) : <span className="text-muted">–</span>}
        {row.last_price_date && <div className="text-[12px] text-muted">{formatDate(row.last_price_date)}</div>}
      </td>
      {!readOnly && (
        <td className="py-2 text-right">
          <IconButton
            label={`${row.party_name} entfernen`}
            onClick={() => {
              if (!remove.isPending) remove.mutate(undefined);
            }}
          >
            <Trash2 size={15} aria-hidden="true" />
          </IconButton>
        </td>
      )}
    </tr>
  );
}

function AddSupplier({ item }: { item: Item }) {
  const [q, setQ] = useState("");
  const [party, setParty] = useState<{ id: string; label: string } | null>(null);
  const [number, setNumber] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const hits = useSupplierSearch(party ? "" : q);
  const add = useArtikelMutation((body: { party_id: string; supplier_number: string }) =>
    http.post<SupplierItem>(`/api/artikel/items/${item.id}/suppliers`, body),
  );

  async function submit() {
    if (!party) return;
    setErrors({});
    setMessage(null);
    try {
      await add.mutateAsync({ party_id: party.id, supplier_number: number });
      setParty(null);
      setQ("");
      setNumber("");
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setMessage(err.message);
      setErrors(err.fields);
    }
  }

  return (
    <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
      <div className="grid grid-cols-1 items-start gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,200px)_auto]">
        <Field label="Lieferant hinzufügen" error={errors.party_id}>
          {(fid) =>
            party ? (
              <div className="flex min-h-[38px] items-center gap-2">
                <span className="font-semibold">{party.label}</span>
                <IconButton label="Anderen Lieferanten wählen" onClick={() => setParty(null)}>
                  <X size={15} aria-hidden="true" />
                </IconButton>
              </div>
            ) : (
              <div className="relative">
                <Input
                  id={fid}
                  type="search"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Lieferant suchen: Name, Nummer …"
                />
                {q.trim() && (
                  <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
                    {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
                    {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Lieferant gefunden.</li>}
                    {hits.data?.map((p) => (
                      <li key={p.id}>
                        <button
                          type="button"
                          onClick={() => setParty({ id: p.id, label: p.display_name })}
                          className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
                        >
                          <span>
                            <span className="font-mono text-[12px] text-muted">{p.number}</span> {p.display_name}
                          </span>
                          <span className="text-muted">{p.city ?? ""}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )
          }
        </Field>
        <Field label="Artikelnummer beim Lieferanten" error={errors.supplier_number}>
          {(fid) => <Input id={fid} value={number} onChange={(e) => setNumber(e.target.value)} maxLength={60} />}
        </Field>
        <FieldAction>
          <Button onClick={submit} disabled={!party || add.isPending}>
            Hinzufügen
          </Button>
        </FieldAction>
      </div>
      <ErrorBox message={message} />
    </div>
  );
}
