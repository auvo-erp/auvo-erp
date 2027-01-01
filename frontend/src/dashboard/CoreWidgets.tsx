import { Link } from "react-router";

import { useHealth, useModules } from "../api/client";
import type { Role } from "../api/parties";
import { useParties } from "../api/parties";
import { useFavorites } from "../api/preferences";
import { resolveFavorites, useNavEntries } from "../components/navEntries";
import type { WidgetProps } from "./types";

/** Favoriten der Navigation als Kacheln. */
export function QuickWidget() {
  const { all } = useNavEntries();
  const entries = resolveFavorites(useFavorites(), all);
  if (entries.length === 0) {
    return (
      <p className="m-0 text-muted">
        Noch keine Favoriten. Hefte Seiten über den Stern neben einem Eintrag in der Navigation an.
      </p>
    );
  }
  return (
    <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-2.5 p-0">
      {entries.map(({ to, label, icon: Icon }) => (
        <li key={to}>
          <Link
            to={to}
            className="flex items-center gap-2.5 border border-line bg-head px-3 py-2.5 text-text no-underline hover:border-accent"
          >
            <Icon size={16} aria-hidden="true" className="shrink-0 text-accent" />
            <span className="truncate">{label}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

const ROLES: Record<string, string> = { customer: "Kunde", supplier: "Lieferant", prospect: "Interessent" };

/** Zuletzt angelegte Partner, wahlweise nur einer Rolle. */
export function NewPartiesWidget({ config }: WidgetProps) {
  const limit = Math.min(Math.max(Number(config.count) || 5, 1), 20);
  const role = (config.role || undefined) as Role | undefined;
  const q = useParties({ sort: "-created", limit, offset: 0, role });
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error.message}</p>;
  const items = q.data?.items ?? [];
  if (items.length === 0) return <p className="m-0 text-muted">Noch keine Partner angelegt.</p>;
  return (
    <ul className="m-0 list-none p-0">
      {items.map((p) => (
        <li key={p.id} className="flex items-center justify-between gap-3 border-b border-line-soft py-2 last:border-0">
          <Link to={`/kunden/${p.id}`} className="min-w-0 truncate font-semibold text-text no-underline hover:underline">
            {p.display_name}
          </Link>
          <span className="shrink-0 text-[12.5px] text-muted">
            {[p.is_customer && ROLES.customer, p.is_supplier && ROLES.supplier, p.is_prospect && ROLES.prospect]
              .filter(Boolean)
              .join(", ")}{" "}
            · {p.number}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** API, Datenbank, Kern-Version und Module (für Administratoren). */
export function SystemWidget() {
  const health = useHealth();
  const modules = useModules(true);
  const total = modules.data?.length ?? 0;
  const active = modules.data?.filter((m) => m.status === "active").length ?? 0;
  const problems = modules.data?.filter((m) => m.status === "error") ?? [];
  const rows: [string, string, boolean][] = [
    ["API", health.isLoading ? "…" : health.isSuccess ? "Erreichbar" : "Gestört", health.isSuccess],
    ["Datenbank", health.isLoading ? "…" : health.data?.database === "ok" ? "Verbunden" : "Nicht erreichbar", health.data?.database === "ok"],
    ["Kern-Version", health.data?.version ?? "…", true],
    [
      "Module",
      modules.isLoading ? "…" : `${active} von ${total} aktiv${problems.length ? `, ${problems.length} mit Fehler` : ""}`,
      problems.length === 0,
    ],
  ];
  return (
    <dl className="m-0 grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
      {rows.map(([label, value, ok]) => (
        <div key={label} className="border border-line-soft bg-head px-3 py-2.5">
          <dt className="text-[12.5px] text-muted">{label}</dt>
          <dd className={`m-0 mt-1 font-semibold ${ok ? "text-text" : "text-warn-text"}`}>{value}</dd>
        </div>
      ))}
      {problems.length > 0 && (
        <div className="col-span-full text-[12.5px]">
          <Link to="/system/module" className="text-blue no-underline hover:underline">
            Module mit Fehler ansehen →
          </Link>
        </div>
      )}
    </dl>
  );
}
