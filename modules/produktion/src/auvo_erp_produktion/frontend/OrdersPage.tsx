import { useState } from "react";

import {
  Badge,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  FilterChips,
  type FilterOption,
  formatDate,
  Input,
  Link,
  SearchBar,
  Select,
  Textarea,
  useCan,
  useListParams,
  useNavigate,
} from "@auvo/core";

import { useCreateOrder, useOrders, useRecipes } from "./api";

const FILTERS: FilterOption<string>[] = [
  { value: undefined, label: "Alle" },
  { value: "planned", label: "Geplant" },
  { value: "running", label: "Läuft" },
  { value: "done", label: "Fertig" },
  { value: "cancelled", label: "Storniert" },
];

export const STATUS_LABEL: Record<string, string> = {
  planned: "Geplant",
  running: "Läuft",
  done: "Fertig",
  cancelled: "Storniert",
};

/** Produktionsaufträge: Liste mit Prüf-Hinweisen (Mangel/Termin) und Anlage. */
export function OrdersPage() {
  const list = useListParams();
  const navigate = useNavigate();
  const status = list.get("status");
  const canWrite = useCan("produktion.write");
  const q = list.get("q") ?? "";
  const orders = useOrders(status, q);
  const recipes = useRecipes();
  const create = useCreateOrder();
  const [recipeId, setRecipeId] = useState("");
  const [quantity, setQuantity] = useState("");
  const [startDate, setStartDate] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [notes, setNotes] = useState("");

  const submit = async () => {
    if (!recipeId || !quantity) return;
    try {
      const order = await create.mutateAsync({
        recipe_id: recipeId,
        quantity,
        start_date: startDate || null,
        due_date: dueDate || null,
        notes: notes.trim() || null,
      });
      setQuantity("");
      setStartDate("");
      setDueDate("");
      setNotes("");
      navigate(`/produktion/${order.id}`);
    } catch {
      /* Fehler unten */
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Produktionsaufträge</h1>
        <p className="mt-1 mb-0 text-muted">
          {orders.data ? `${orders.data.length} Aufträge` : "…"}
        </p>
      </div>

      {canWrite && (
        <Card>
          <CardTitle title="Neuen Produktionsauftrag anlegen" />
          <div className="mt-3 grid gap-3 md:grid-cols-4">
            <Field label="Stückliste (Endprodukt)">
              {(id) => (
                <Select id={id} value={recipeId} onChange={(e) => setRecipeId(e.target.value)}>
                  <option value="">Bitte wählen …</option>
                  {(recipes.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>{r.item_name} ({r.item_number})</option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Menge">
              {(id) => <Input id={id} inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} />}
            </Field>
            <Field label="Start">
              {(id) => <Input id={id} type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />}
            </Field>
            <Field label="Fertig bis">
              {(id) => <Input id={id} type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />}
            </Field>
          </div>
          <div className="mt-3">
            <Field label="Notiz">
              {(id) => <Textarea id={id} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}
            </Field>
          </div>
          <ErrorBox message={create.isError ? create.error.message : null} />
          <div className="mt-3 flex justify-end">
            <Button variant="primary" disabled={create.isPending || !recipeId || !quantity} onClick={() => void submit()}>
              {create.isPending ? "Legt an …" : "Produktionsauftrag anlegen"}
            </Button>
          </div>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar value={q} onSearch={(v) => list.set({ q: v })} label="Produktionsaufträge durchsuchen" placeholder="Nummer, Endprodukt …" />
        <FilterChips label="Status" options={FILTERS} value={status} onChange={(v) => list.set({ status: v })} />
      </div>

      <Card className="overflow-x-auto p-0">
        {orders.isError && <p className="m-5 text-warn-text">{orders.error.message}</p>}
        {orders.data && orders.data.length === 0 && <p className="m-5 text-muted">Keine Produktionsaufträge.</p>}
        {orders.data && orders.data.length > 0 && (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="px-4 py-2.5 font-medium">Nummer</th>
                <th className="px-4 py-2.5 font-medium">Endprodukt</th>
                <th className="px-4 py-2.5 font-medium">Menge</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Fertig bis</th>
                <th className="px-4 py-2.5 font-medium">Hinweise</th>
              </tr>
            </thead>
            <tbody>
              {orders.data.map((o) => (
                <tr key={o.id} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5"><Link to={`/produktion/${o.id}`}>{o.number}</Link></td>
                  <td className="px-4 py-2.5">{o.product_name}</td>
                  <td className="px-4 py-2.5 tabular-nums">{o.completed_quantity} / {o.quantity}</td>
                  <td className="px-4 py-2.5"><Badge tone={o.status === "done" ? "good" : o.status === "cancelled" ? "cancelled" : o.status === "running" ? "accent" : "neutral"}>{STATUS_LABEL[o.status] ?? o.status}</Badge></td>
                  <td className="px-4 py-2.5 text-muted">{o.due_date ? formatDate(o.due_date) : "–"}</td>
                  <td className="px-4 py-2.5">
                    {(o.checks?.shortages.length ?? 0) > 0 && <Badge tone="warn">Material fehlt</Badge>}{" "}
                    {(o.checks?.warnings.length ?? 0) > 0 && <Badge tone="warn">Termin prüfen</Badge>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
