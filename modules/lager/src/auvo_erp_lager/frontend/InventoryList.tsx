import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  ErrorBox,
  Field,
  formatDate,
  http,
  Input,
  Link,
  Select,
  useCan,
  useNavigate,
} from "@auvo/core";

import { type Inventory, todayIso, useCategories, useInventories, useLagerMutation } from "./api";

/** Inventuren: laufende fortsetzen, neue starten, abgeschlossene ansehen. */
export function InventoryList() {
  const canWrite = useCan("lager.write");
  const list = useInventories();
  const running = list.data?.find((i) => i.status === "open");
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Inventur</h1>
        <p className="mt-1 mb-0 text-muted">
          Beim Start wird der Bestand als Soll festgehalten. Der Abschluss bucht die Differenz zwischen Gezähltem und dem
          Bestand zu diesem Zeitpunkt; was nach dem Start zu- oder abgeht, bleibt so erhalten.
        </p>
      </div>
      {canWrite && !running && list.data && <StartForm />}
      {list.error && <ErrorBox message={list.error.message} />}
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[640px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">STICHTAG</th>
              <th className="px-3 py-2.5 font-semibold">UMFANG</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-4 py-2.5 text-right font-semibold">GEZÄHLT</th>
            </tr>
          </thead>
          <tbody>
            {list.isLoading && (
              <tr>
                <td colSpan={4} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {list.data?.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-muted">
                  Noch keine Inventur.
                </td>
              </tr>
            )}
            {list.data?.map((i) => (
              <tr key={i.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3">
                  <Link to={`/lager/inventur/${i.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {formatDate(i.count_date)}
                  </Link>
                </td>
                <td className="px-3 py-3 text-muted">{i.category_name ? `Warengruppe ${i.category_name}` : "alle Artikel"}</td>
                <td className="px-3 py-3">
                  {i.status === "open" ? (
                    <span className="font-semibold text-accent">läuft</span>
                  ) : (
                    <span className="text-muted">abgeschlossen am {formatDate(i.closed_at)}</span>
                  )}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {i.counted_count} / {i.line_count}
                  {i.status === "closed" && <div className="text-[12px] text-muted">{i.booked_count} Differenzen gebucht</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function StartForm() {
  const navigate = useNavigate();
  const categories = useCategories();
  const [categoryId, setCategoryId] = useState("");
  const [day, setDay] = useState(todayIso());
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const start = useLagerMutation(() =>
    http.post<Inventory>("/api/lager/inventories", { category_id: categoryId || null, count_date: day, note: note || null }),
  );

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const inv = await start.mutateAsync(undefined);
      navigate(`/lager/inventur/${inv.id}`);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <CardTitle title="Neue Inventur" sub="Alle geführten Artikel oder nur eine Warengruppe." />
        <div className="grid gap-4 md:grid-cols-3">
          <Field label="Umfang">
            {(fid) => (
              <Select id={fid} value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
                <option value="">Alle Artikel</option>
                {categories.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    Warengruppe {c.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Stichtag">{(fid) => <Input id={fid} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}</Field>
          <Field label="Notiz">{(fid) => <Input id={fid} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
        </div>
        {error && <ErrorBox message={error} />}
        <div>
          <Button type="submit" variant="primary" disabled={start.isPending}>
            Inventur starten
          </Button>
        </div>
      </form>
    </Card>
  );
}
