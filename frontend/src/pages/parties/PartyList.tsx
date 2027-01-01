import { useCan } from "../../api/auth";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";

import { KIND_LABEL, ROLE_LABEL, type Role, roles, useParties } from "../../api/parties";
import { Button } from "../../components/form";
import { SearchBar } from "../../components/listing";
import { Badge } from "../../components/feedback";
import { Card } from "../../components/ui";

const PAGE = 50;
const ROLE_TONE: Record<Role, string> = {
  customer: "border-accent text-accent bg-accent-bg",
  supplier: "border-violet text-violet-text bg-violet-bg",
  prospect: "border-warn text-warn-text bg-warn-bg",
};

export function RolePill({ role }: { role: Role }) {
  return (
    <span className={`whitespace-nowrap border px-2 py-0.5 text-[11px] font-semibold ${ROLE_TONE[role]}`}>
      {ROLE_LABEL[role]}
    </span>
  );
}

/**
 * Liste der Partner. „Kunden“ (`/kunden`) zeigt alle außer reinen Lieferanten, mit Filtern
 * Kunden und Interessenten; „Lieferanten“ (`/lieferanten`) nur Lieferanten. Wer beides ist,
 * steht in beiden Listen.
 */
/** Lieferantenliste (`/lieferanten`). */
export function SupplierList() {
  return <PartyList scope="suppliers" />;
}

export function PartyList({ scope = "customers" }: { scope?: "customers" | "suppliers" }) {
  const suppliers = scope === "suppliers";
  const canWrite = useCan("parties.write");
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const role = suppliers ? "supplier" : ((params.get("rolle") as Role | null) ?? undefined);
  const archived = params.get("archiv") === "1";
  const offset = Number(params.get("ab") ?? 0);

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  }

  const { data, isLoading, isError, error, isFetching } = useParties({
    q: q || undefined,
    role,
    no_pure_suppliers: !suppliers && !role ? true : undefined,
    archived: archived || undefined,
    limit: PAGE,
    offset,
  });

  const filters: { label: string; role?: Role }[] = suppliers
    ? []
    : [{ label: "Alle" }, { label: "Kunden", role: "customer" }, { label: "Interessenten", role: "prospect" }];

  // alte Adresse /kunden?rolle=supplier
  if (!suppliers && role === "supplier") return <Navigate to="/lieferanten" replace />;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">{suppliers ? "Lieferanten" : "Kunden"}</h1>
          <p className="mt-1 mb-0 text-muted">
            {data ? `${data.total} ${archived ? "archivierte " : ""}Einträge` : "…"}
          </p>
        </div>
        {canWrite && (
        <Button variant="primary" onClick={() => navigate(suppliers ? "/kunden/neu?rolle=lieferant" : "/kunden/neu")}>
          <Plus size={16} aria-hidden="true" /> Neu anlegen
        </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar
          value={q}
          onSearch={(v) => update({ q: v || null, ab: null })}
          label={suppliers ? "Lieferanten durchsuchen" : "Kunden durchsuchen"}
          placeholder="Name, Nummer, Ort, Telefon, E-Mail …"
        />
        {filters.length > 0 && (
          <div role="group" aria-label="Rolle" className="flex flex-wrap gap-1.5">
            {filters.map((f) => {
              const on = role === f.role;
              return (
                <button
                  key={f.label}
                  type="button"
                  aria-pressed={on}
                  onClick={() => update({ rolle: f.role ?? null, ab: null })}
                  className={`border px-3 py-1.5 text-[12.5px] font-semibold ${
                    on ? "border-accent bg-accent-bg text-accent" : "border-line text-muted hover:text-text"
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>
        )}
        <label className="ml-auto inline-flex items-center gap-2 text-muted">
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => update({ archiv: e.target.checked ? "1" : null, ab: null })}
            className="size-4 accent-[var(--color-accent)]"
          />
          Archivierte anzeigen
        </label>
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[760px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NR.</th>
              <th className="px-3 py-2.5 font-semibold">NAME</th>
              <th className="px-3 py-2.5 font-semibold">ORT</th>
              <th className="px-3 py-2.5 font-semibold">ANSPRECHPARTNER</th>
              <th className="px-3 py-2.5 font-semibold">KONTAKT</th>
              <th className="px-4 py-2.5 font-semibold">ROLLE</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-muted">
                  {q || (role && !suppliers)
                    ? "Keine Treffer."
                    : `Noch keine Einträge. Lege den ersten ${suppliers ? "Lieferanten" : "Kunden"} an.`}
                </td>
              </tr>
            )}
            {data?.items.map((p) => (
              <tr key={p.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3 font-mono text-[12.5px] text-muted">{p.number}</td>
                <td className="px-3 py-3">
                  <Link to={`/kunden/${p.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {p.display_name}
                  </Link>
                  <div className="text-[12px] text-faint">{KIND_LABEL[p.kind]}</div>
                </td>
                <td className="px-3 py-3 text-soft">{p.city ?? "–"}</td>
                <td className="px-3 py-3 text-soft">{p.primary_contact ?? "–"}</td>
                <td className="px-3 py-3 text-soft">
                  <div>{p.email ?? ""}</div>
                  <div className="text-[12px] text-faint">{p.phone ?? ""}</div>
                </td>
                <td className="px-4 py-3">
                  <div className="flex flex-wrap gap-1">
                    {p.locked && <Badge tone="warn">Gesperrt</Badge>}
                    {p.no_marketing && <Badge>Werbesperre</Badge>}
                    {roles(p).map((r) => (
                      <RolePill key={r} role={r} />
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.total > PAGE && (
          <div className="flex items-center justify-between border-t border-line-soft px-4 py-3 text-[12.5px] text-muted">
            <span>
              {offset + 1}–{Math.min(offset + PAGE, data.total)} von {data.total}
            </span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => update({ ab: String(Math.max(0, offset - PAGE)) })}>
                <ChevronLeft size={15} aria-hidden="true" /> Zurück
              </Button>
              <Button
                variant="ghost"
                disabled={offset + PAGE >= data.total}
                onClick={() => update({ ab: String(offset + PAGE) })}
              >
                Weiter <ChevronRight size={15} aria-hidden="true" />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
