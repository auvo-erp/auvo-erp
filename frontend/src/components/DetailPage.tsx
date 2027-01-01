import { ArrowLeft } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef } from "react";
import { Link, useBlocker, useSearchParams } from "react-router";

import { useDialog } from "./dialog";
import { Button } from "./form";
import { TAB_BAR, tabStyle } from "./ui";

/**
 * Aufbau von Detailseiten (Belege, Stammdaten; seit 0.35):
 *
 *   <DetailHeader back={{ to: "/artikel", label: "Artikel" }} number="10023" title="T-Shirt"
 *     badges={<Badge tone="good">Aktiv</Badge>} figures={[{ label: "VK", value: "19,99 €" }]}
 *     dirty={dirty} saving={save.isPending} onSave={save} actions={…} />
 *   <DetailTabs label="Bereiche des Artikels" tabs={[{ key: "overview", label: "Übersicht", render: () => … }]}
 *     aside={…} />
 *
 * Der Kopf bleibt beim Scrollen stehen; bei ungespeicherten Änderungen zeigt er „Ungespeichert“
 * und den Speichern-Knopf. Der Tab steht in der Adresse (`?tab=`); nur der offene wird gerendert,
 * Formularzustand gehört deshalb in die Seite, nicht in den Tab.
 */

export type Figure = { label: string; value: ReactNode; tone?: "warn" | "good" };

/** Eine Kennzahl im Kopf (innerhalb von `DetailHeader`); für Module, die über `extraFigures`
 *  eigene Kennzahlen liefern. */
export function FigureItem({ label, value, tone }: Figure) {
  return (
    <div className="flex flex-col">
      <dt className="text-[11px] font-semibold tracking-wide text-faint uppercase">{label}</dt>
      <dd className={`m-0 text-[15px] font-semibold tabular-nums ${tone === "warn" ? "text-warn-text" : tone === "good" ? "text-good-text" : ""}`}>
        {value}
      </dd>
    </div>
  );
}

export function DetailHeader({
  back,
  title,
  number,
  badges,
  figures = [],
  extraFigures,
  actions,
  dirty = false,
  saving = false,
  onSave,
  saveLabel = "Speichern",
}: {
  back?: { to: string; label: string };
  title: ReactNode;
  /** Nummer vor dem Titel (Artikel-, Belegnummer) */
  number?: string | null;
  badges?: ReactNode;
  figures?: Figure[];
  /** weitere Kennzahlen als `FigureItem`, z. B. aus anderen Modulen über `<ModuleSlot fallback={null} />` */
  extraFigures?: ReactNode;
  /** weitere Aktionen rechts (Knöpfe) */
  actions?: ReactNode;
  dirty?: boolean;
  saving?: boolean;
  /** ohne: kein Speichern-Knopf (z. B. gebuchte Belege) */
  onSave?: () => void;
  saveLabel?: string;
}) {
  return (
    // Am PC scrollt <main> mit eigenem Innenabstand: ohne -top-5 klebte der Kopf 20 px zu tief
    <div className="sticky top-0 z-30 -mx-5 -mt-5 md:-top-5 flex flex-col gap-2 border-b border-line-soft bg-bg/95 px-5 pt-4 pb-3 backdrop-blur md:-mx-6 md:px-6">
      {back && (
        <Link to={back.to} className="inline-flex w-fit items-center gap-1 text-[12.5px] text-muted no-underline hover:text-text">
          <ArrowLeft size={14} aria-hidden="true" /> {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <div className="flex min-w-[220px] flex-1 flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="m-0 text-xl font-semibold tracking-tight">
            {number && <span className="mr-2 font-mono text-[15px] font-normal text-muted">{number}</span>}
            {number && " "}
            {title}
          </h1>
          {badges}
        </div>
        {(figures.length > 0 || extraFigures) && (
          <dl className="m-0 flex flex-wrap gap-x-5 gap-y-1">
            {figures.map((f) => (
              <FigureItem key={f.label} {...f} />
            ))}
            {extraFigures}
          </dl>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {dirty && (
            <span role="status" className="text-[12.5px] font-semibold text-warn-text">
              Ungespeichert
            </span>
          )}
          {actions}
          {onSave && (
            <Button type="button" variant="primary" disabled={saving || !dirty} onClick={onSave}>
              {saving ? "Speichert …" : saveLabel}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export type DetailTab = {
  key: string;
  label: string;
  /** Anzahl hinter dem Namen, z. B. Varianten (6) */
  count?: number;
  /** Tab ausblenden (z. B. ohne Recht oder bei neuen Datensätzen) */
  hidden?: boolean;
  render: () => ReactNode;
};

/** Offener Tab aus `?tab=`; unbekannte oder ausgeblendete fallen auf den ersten zurück. */
export function useDetailTab(tabs: Pick<DetailTab, "key" | "hidden">[]): [string, (key: string) => void] {
  const [params, setParams] = useSearchParams();
  const visible = tabs.filter((t) => !t.hidden);
  const wanted = params.get("tab");
  const current = visible.find((t) => t.key === wanted)?.key ?? visible[0]?.key ?? "";
  const select = useCallback(
    (key: string) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (key === visible[0]?.key) next.delete("tab");
          else next.set("tab", key);
          return next;
        },
        { replace: true },
      ),
    [setParams, visible],
  );
  return [current, select];
}

export function DetailTabs({ label, tabs, aside }: { label: string; tabs: DetailTab[]; aside?: ReactNode }) {
  const [current, select] = useDetailTab(tabs);
  const visible = tabs.filter((t) => !t.hidden);
  const tab = visible.find((t) => t.key === current);
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function onKeyDown(e: React.KeyboardEvent, index: number) {
    // Pfeiltasten wechseln den Tab (WAI-ARIA Tabs)
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = visible[(index + step + visible.length) % visible.length];
    select(next.key);
    refs.current[next.key]?.focus();
  }

  return (
    <div className="flex flex-col gap-4">
      {visible.length > 1 && (
        <div role="tablist" aria-label={label} className={TAB_BAR}>
          {visible.map((t, i) => {
            const on = t.key === current;
            return (
              <button
                key={t.key}
                ref={(el) => {
                  refs.current[t.key] = el;
                }}
                type="button"
                role="tab"
                id={`tab-${t.key}`}
                aria-selected={on}
                aria-controls={`panel-${t.key}`}
                tabIndex={on ? 0 : -1}
                onClick={() => select(t.key)}
                onKeyDown={(e) => onKeyDown(e, i)}
                className={tabStyle(on)}
              >
                {t.label}
                {t.count !== undefined && " "}
                {t.count !== undefined && <span className="ml-1.5 text-[12px] text-faint tabular-nums">{t.count}</span>}
              </button>
            );
          })}
        </div>
      )}
      <div className={aside ? "grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_320px]" : ""}>
        <div role="tabpanel" id={`panel-${current}`} aria-labelledby={`tab-${current}`} className="flex min-w-0 flex-col gap-4">
          {tab?.render()}
        </div>
        {aside && <aside className="flex flex-col gap-4 xl:sticky xl:top-28">{aside}</aside>}
      </div>
    </div>
  );
}

/**
 * Warnt vor dem Verlassen der Seite mit ungespeicherten Änderungen (andere Seite, Neuladen,
 * Fenster schließen). Tabwechsel auf derselben Seite sind erlaubt. `allowNext()` vor einer
 * eigenen Weiterleitung nach dem Speichern aufrufen.
 */
export function useUnsavedChanges(dirty: boolean): { allowNext: () => void } {
  const dialog = useDialog();
  const allowed = useRef(false);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && !allowed.current && currentLocation.pathname !== nextLocation.pathname,
  );
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    void dialog
      .confirm({
        title: "Ungespeicherte Änderungen verwerfen?",
        message: "Die Änderungen auf dieser Seite sind noch nicht gespeichert.",
        confirmLabel: "Verwerfen",
        cancelLabel: "Weiter bearbeiten",
        danger: true,
      })
      .then((ok) => (ok ? blocker.proceed() : blocker.reset()));
  }, [blocker, dialog]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  return { allowNext: () => (allowed.current = true) };
}
