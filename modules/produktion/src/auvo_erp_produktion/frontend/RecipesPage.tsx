import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";

import {
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  Input,
  Select,
  Textarea,
  useCan,
  useDialog,
} from "@auvo/core";

import { useItemChoices, useRecipes, useSaveRecipe, type Recipe } from "./api";

type DraftLine = { kind: string; item_id: string; quantity_per_unit: string; waste_percent: string };

const emptyLine = (): DraftLine => ({ kind: "material", item_id: "", quantity_per_unit: "1", waste_percent: "0" });

/** Stücklisten pflegen: Endprodukt wählen, Positionen (Material mit Verschnitt / Arbeitszeit) erfassen. */
export function RecipesPage() {
  const canWrite = useCan("produktion.write");
  const dialog = useDialog();
  const recipes = useRecipes();
  const save = useSaveRecipe();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [itemId, setItemId] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([emptyLine()]);
  const [itemQuery, setItemQuery] = useState("");
  const finishedChoices = useItemChoices("finished", "");
  const materialChoices = useItemChoices("material", itemQuery);

  const load = (recipe: Recipe) => {
    setEditingId(recipe.id);
    setItemId(recipe.item_id);
    setNotes(recipe.notes ?? "");
    setLines(
      recipe.lines.map((l) => ({
        kind: l.kind,
        item_id: l.item_id ?? "",
        quantity_per_unit: l.quantity_per_unit,
        waste_percent: l.waste_percent,
      })),
    );
  };

  const setLine = (i: number, patch: Partial<DraftLine>) =>
    setLines((prev) => prev.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));

  const submit = async () => {
    if (!itemId) {
      await dialog.alert({ title: "Endprodukt fehlt", message: "Bitte ein produzierbares Endprodukt auswählen." });
      return;
    }
    try {
      await save.mutateAsync({
        item_id: itemId,
        notes: notes.trim() || null,
        lines: lines.map((l) => ({
          kind: l.kind,
          item_id: l.item_id || null,
          quantity_per_unit: l.quantity_per_unit,
          waste_percent: l.kind === "material" ? l.waste_percent : "0",
        })),
      });
      setEditingId(null);
      setItemId("");
      setLines([emptyLine()]);
      setNotes("");
    } catch {
      /* Fehler unten */
    }
  };

  useEffect(() => {
    void itemQuery;
  }, [itemQuery]);

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Stücklisten</h1>
        <p className="mt-1 mb-0 text-muted">Rezept je Endprodukt: Rohmaterialien (mit Verschnitt) plus Arbeitszeit.</p>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle title="Bestehende Stücklisten" />
          {recipes.isError && <p className="mt-3 text-warn-text">{recipes.error.message}</p>}
          <ul className="mt-3 flex list-none flex-col gap-2 p-0">
            {(recipes.data ?? []).map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  className={`w-full border px-3 py-2 text-left ${editingId === r.id ? "border-accent bg-card-hover" : "border-line"}`}
                  onClick={() => load(r)}
                >
                  <span className="font-semibold">{r.item_name}</span>{" "}
                  <span className="text-muted">({r.item_number}) — {r.lines.length} Positionen</span>
                </button>
              </li>
            ))}
            {recipes.data?.length === 0 && <li className="text-muted">Noch keine Stücklisten.</li>}
          </ul>
        </Card>

        {canWrite && (
          <Card>
            <CardTitle title={editingId ? "Stückliste bearbeiten" : "Neue Stückliste"} />
            <div className="mt-3 flex flex-col gap-3">
              <Field label="Endprodukt (produzierbar)">
                {(id) => (
                  <Select id={id} value={itemId} onChange={(e) => setItemId(e.target.value)}>
                    <option value="">Bitte wählen …</option>
                    {(finishedChoices.data ?? []).map((c) => (
                      <option key={c.id} value={c.id}>{c.name} ({c.number})</option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="Artikel suchen (für Materialpositionen)">
                {(id) => <Input id={id} value={itemQuery} onChange={(e) => setItemQuery(e.target.value)} placeholder="Name oder Nummer …" />}
              </Field>
              {lines.map((line, i) => (
                <div key={i} className="grid items-end gap-2 sm:grid-cols-[130px_1fr_90px_90px_36px]">
                  <Field label={i === 0 ? "Art" : ""}>
                    {(id) => (
                      <Select id={id} value={line.kind} onChange={(e) => setLine(i, { kind: e.target.value })}>
                        <option value="material">Material</option>
                        <option value="labor">Arbeitszeit</option>
                      </Select>
                    )}
                  </Field>
                  <Field label={i === 0 ? (line.kind === "material" ? "Rohmaterial" : "Arbeitsplatz (optional leer)") : ""}>
                    {(id) => (
                      <Select id={id} value={line.item_id} onChange={(e) => setLine(i, { item_id: e.target.value })}>
                        <option value="">{line.kind === "material" ? "Bitte wählen …" : "– ohne Artikel –"}</option>
                        {(materialChoices.data ?? []).map((c) => (
                          <option key={c.id} value={c.id}>{c.name} ({c.number})</option>
                        ))}
                      </Select>
                    )}
                  </Field>
                  <Field label={i === 0 ? "Menge/Stück" : ""} hint={line.kind === "labor" ? "Stunden" : undefined}>
                    {(id) => <Input id={id} inputMode="decimal" value={line.quantity_per_unit} onChange={(e) => setLine(i, { quantity_per_unit: e.target.value })} />}
                  </Field>
                  <Field label={i === 0 ? "Verschnitt %" : ""}>
                    {(id) => (
                      <Input
                        id={id}
                        inputMode="decimal"
                        disabled={line.kind !== "material"}
                        value={line.waste_percent}
                        onChange={(e) => setLine(i, { waste_percent: e.target.value })}
                      />
                    )}
                  </Field>
                  <Button type="button" variant="ghost" aria-label="Position entfernen" onClick={() => setLines((prev) => prev.filter((_, idx) => idx !== i))}>
                    <Trash2 size={15} aria-hidden="true" />
                  </Button>
                </div>
              ))}
              <div>
                <Button type="button" onClick={() => setLines((prev) => [...prev, emptyLine()])}>
                  <Plus size={15} aria-hidden="true" /> Position dazu
                </Button>
              </div>
              <Field label="Notiz">
                {(id) => <Textarea id={id} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />}
              </Field>
              <ErrorBox message={save.isError ? save.error.message : null} />
              <div className="flex justify-end gap-2">
                {editingId && (
                  <Button type="button" onClick={() => { setEditingId(null); setItemId(""); setLines([emptyLine()]); setNotes(""); }}>
                    Neu anlegen statt bearbeiten
                  </Button>
                )}
                <Button type="button" variant="primary" disabled={save.isPending} onClick={() => void submit()}>
                  {save.isPending ? "Speichert …" : "Stückliste speichern"}
                </Button>
              </div>
            </div>
          </Card>
        )}
      </div>
    </div>
  );
}
