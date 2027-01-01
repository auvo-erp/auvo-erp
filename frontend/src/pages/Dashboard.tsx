import { useParams } from "react-router";

import { useMenu } from "../api/client";
import { type Dashboard as DashboardData, useDashboard, useResetDashboard, useSaveDashboard } from "../api/dashboard";
import { Button, ErrorBox } from "../components/form";
import { PageLoading } from "../components/Layout";
import { areaLabel } from "../components/navEntries";
import { catalogFor, defaultItems, moduleAreas, useWidgetCatalog } from "../dashboard/catalog";
import { DashboardBoard } from "../dashboard/DashboardBoard";

/** Haupt-Dashboard des Benutzers (eigenes, Vorlage seiner Rolle oder Standardauswahl). */
export function Dashboard() {
  return <DashboardPage area="main" />;
}

/** Dashboard eines Bereichs der Navigation (`/dashboard/<bereich>`, seit 0.40). */
export function AreaDashboard() {
  const { area = "" } = useParams();
  if (!areaLabel(area)) return <ErrorBox message="Diesen Bereich gibt es nicht." />;
  return <DashboardPage key={area} area={area} />;
}

function DashboardPage({ area }: { area: string }) {
  const q = useDashboard(area);
  const menu = useMenu();
  if (q.isLoading || menu.isLoading) return <PageLoading />;
  if (q.isError || !q.data) return <ErrorBox message={q.error?.message ?? "Dashboard nicht verfügbar"} />;
  // nach Speichern oder Zurücksetzen neu aufbauen
  return <DashboardView key={`${q.data.source}:${q.dataUpdatedAt}`} area={area} data={q.data} menu={menu.data ?? []} />;
}

const SOURCE = {
  user: () => "Dein eigenes Dashboard.",
  role: (name: string | null) => `Vorlage der Rolle „${name ?? ""}“. Änderungen speichern ein eigenes Dashboard.`,
  default: () => "Standardauswahl. Änderungen speichern ein eigenes Dashboard.",
};

function DashboardView({
  area,
  data,
  menu,
}: {
  area: string;
  data: DashboardData;
  menu: { module: string; group: string }[];
}) {
  const byModule = moduleAreas(menu);
  const catalog = catalogFor(useWidgetCatalog(), area, byModule);
  const save = useSaveDashboard(area);
  const reset = useResetDashboard(area);
  const items = data.source === "default" ? defaultItems(catalog, area, byModule) : data.items;
  const title = area === "main" ? "Dashboard" : `Dashboard ${areaLabel(area)}`;

  return (
    <div className="flex flex-col gap-4">
      <DashboardBoard
        heading={<h1 className="m-0 text-xl font-semibold tracking-tight">{title}</h1>}
        editNote={SOURCE[data.source](data.role_name)}
        items={items}
        catalog={catalog}
        onSave={(next) => save.mutateAsync(next)}
        saving={save.isPending}
        error={save.error?.message ?? reset.error?.message}
        actions={
          data.source === "user" && (
            <Button variant="ghost" disabled={reset.isPending} onClick={() => reset.mutate()}>
              Auf Vorlage zurücksetzen
            </Button>
          )
        }
      />
    </div>
  );
}
