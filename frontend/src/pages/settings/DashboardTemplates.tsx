import { useState } from "react";

import { useMe } from "../../api/auth";
import { useMenu } from "../../api/client";
import {
  type Dashboard,
  useDashboardTemplate,
  useDashboardTemplates,
  useDeleteDashboardTemplate,
  useSaveDashboardTemplate,
} from "../../api/dashboard";
import { Button, ErrorBox, Field, Select } from "../../components/form";
import { PageLoading } from "../../components/Layout";
import { useNavEntries } from "../../components/navEntries";
import { allWidgets, catalogFor, defaultItems, moduleAreas } from "../../dashboard/catalog";
import { DashboardBoard } from "../../dashboard/DashboardBoard";

/**
 * System → Benutzer & Rechte → Dashboard-Vorlagen (Recht settings.manage): Startlayout je Rolle
 * und Dashboard (Haupt-Dashboard oder Bereich, seit 0.40).
 * Der Katalog zeigt alle Widgets des Kerns und der Module; was ein Benutzer davon nicht sehen
 * darf, bleibt bei ihm ausgeblendet.
 */
export function DashboardTemplates() {
  const templates = useDashboardTemplates();
  const { areas } = useNavEntries();
  const [roleId, setRoleId] = useState("");
  const [area, setArea] = useState("main");
  if (templates.isLoading) return <PageLoading />;
  if (templates.isError) return <ErrorBox message={templates.error.message} />;
  const list = templates.data ?? [];
  const selected = roleId || list[0]?.role_id || "";
  const withTemplate = new Set(list.find((t) => t.role_id === selected)?.areas ?? []);
  const dashboards = [{ key: "main", label: "Haupt-Dashboard" }, ...areas.map((a) => ({ key: a.key, label: a.label }))];

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Dashboard-Vorlagen</h1>
        <p className="mt-1 mb-0 text-muted">
          Startlayout je Rolle. Hat ein Benutzer mehrere Rollen, gilt die erste in dieser Liste. Eigene Änderungen
          der Benutzer bleiben unberührt, bis sie „Auf Vorlage zurücksetzen“ wählen.
        </p>
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <Field label="Rolle" className="w-full max-w-sm">
          {(id) => (
            <Select id={id} value={selected} onChange={(e) => setRoleId(e.target.value)}>
              {list.map((t) => (
                <option key={t.role_id} value={t.role_id}>
                  {t.role_name}
                  {t.has_template ? "" : " (ohne Vorlage)"}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Dashboard" className="w-full max-w-xs">
          {(id) => (
            <Select id={id} value={area} onChange={(e) => setArea(e.target.value)}>
              {dashboards.map((d) => (
                <option key={d.key} value={d.key}>
                  {d.label}
                  {withTemplate.has(d.key) ? "" : " (ohne Vorlage)"}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      {selected && <TemplateLoader key={`${selected}:${area}`} roleId={selected} area={area} />}
    </div>
  );
}

function TemplateLoader({ roleId, area }: { roleId: string; area: string }) {
  const q = useDashboardTemplate(roleId, area);
  const [saved, setSaved] = useState(false);
  if (q.isLoading) return <PageLoading />;
  if (q.isError || !q.data) return <ErrorBox message={q.error?.message ?? "Vorlage nicht verfügbar"} />;
  // neu aufbauen, wenn eine Vorlage entsteht oder entfernt wird; Speichern behält die Bearbeitung
  return <TemplateEditor key={q.data.source} roleId={roleId} area={area} data={q.data} saved={saved} setSaved={setSaved} />;
}

function TemplateEditor({
  roleId,
  area,
  data,
  saved,
  setSaved,
}: {
  roleId: string;
  area: string;
  data: Dashboard;
  saved: boolean;
  setSaved: (v: boolean) => void;
}) {
  const save = useSaveDashboardTemplate(roleId, area);
  const remove = useDeleteDashboardTemplate(roleId, area);
  const me = useMe().data;
  const byModule = moduleAreas(useMenu().data ?? []);
  // alle Widgets aktiver Module, unabhängig von den eigenen Rechten (die gelten beim Benutzer)
  const catalog = catalogFor(
    allWidgets().filter((w) => w.module === "core" || me?.modules.includes(w.module)),
    area,
    byModule,
  );
  const items = data.source === "default" ? defaultItems(catalog, area, byModule) : data.items;

  return (
    <>
      <p className="m-0 text-muted" role="status">
        {saved
          ? "Vorlage gespeichert."
          : data.source === "default"
            ? "Diese Rolle hat noch keine Vorlage; angezeigt wird die Standardauswahl."
            : "Gespeicherte Vorlage."}
      </p>
      <DashboardBoard
        items={items}
        catalog={catalog}
        alwaysEditing
        saveLabel="Vorlage speichern"
        onSave={async (next) => {
          await save.mutateAsync(next);
          setSaved(true);
        }}
        saving={save.isPending}
        error={save.error?.message ?? remove.error?.message}
        actions={
          data.source === "role" && (
            <Button
              variant="danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate(undefined, { onSuccess: () => setSaved(false) })}
            >
              Vorlage entfernen
            </Button>
          )
        }
      />
    </>
  );
}
