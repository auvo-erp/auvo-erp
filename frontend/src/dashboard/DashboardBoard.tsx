import "react-grid-layout/css/styles.css";
import "react-resizable/css/styles.css";

import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  GripVertical,
  Move,
  Plus,
  Settings2,
  X,
} from "lucide-react";
import { Component, type ReactNode, Suspense, useState } from "react";
import ReactGridLayout, { type Layout, useContainerWidth } from "react-grid-layout";

import type { ConfigValue, WidgetItem } from "../api/dashboard";
import { Button, Checkbox, ErrorBox, Field, Input, Select } from "../components/form";
import { Card, CardTitle, IconButton } from "../components/ui";
import { type CatalogWidget, newItem, withDefaults } from "./catalog";

export const COLS = 12;
const ROW_HEIGHT = 80;
const MARGIN = 16;
/** schmaler als das: Widgets untereinander, keine Bearbeitung */
const NARROW = 768;

/** Fängt Fehler eines Widgets ab, damit das Dashboard bedienbar bleibt. */
class WidgetBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <p role="alert" className="m-0 text-warn-text">
          Dieses Widget konnte nicht angezeigt werden: {this.state.error.message}
        </p>
      );
    }
    return this.props.children;
  }
}

type Change = Partial<Pick<WidgetItem, "x" | "y" | "w" | "h">>;

/** Position und Größe ändern, im Raster und in den Grenzen des Widgets gehalten. */
export function adjust(item: WidgetItem, widget: CatalogWidget | undefined, d: Change): WidgetItem {
  const s = widget?.size;
  const w = Math.min(Math.max(item.w + (d.w ?? 0), s?.minW ?? 1), s?.maxW ?? COLS, COLS);
  const h = Math.min(Math.max(item.h + (d.h ?? 0), s?.minH ?? 1), s?.maxH ?? 20);
  const x = Math.min(Math.max(item.x + (d.x ?? 0), 0), COLS - w);
  const y = Math.max(item.y + (d.y ?? 0), 0);
  return { ...item, x, y, w, h };
}

/** Lage aus dem Raster übernehmen; unverändert bleibt dieselbe Liste (keine Schleife). */
export function mergeLayout(items: WidgetItem[], layout: Layout): WidgetItem[] {
  let changed = false;
  const next = items.map((i) => {
    const l = layout.find((x) => x.i === i.id);
    if (!l || (l.x === i.x && l.y === i.y && l.w === i.w && l.h === i.h)) return i;
    changed = true;
    return { ...i, x: l.x, y: l.y, w: l.w, h: l.h };
  });
  return changed ? next : items;
}

/**
 * Dashboard mit Widgets: Ansicht und Bearbeitung (Ziehen, Größe an der Ecke, Tastatur,
 * Einstellungen, Katalog). Widgets ohne Recht oder abgeschalteter Module bleiben in `items`,
 * werden aber nicht gezeigt. `onSave` speichert; ohne `onCancel` ist immer Bearbeitung an.
 */
export function DashboardBoard({
  items,
  catalog,
  onSave,
  saving,
  error,
  alwaysEditing = false,
  actions,
  heading,
  editNote,
  saveLabel = "Fertig",
}: {
  items: WidgetItem[];
  catalog: CatalogWidget[];
  onSave: (items: WidgetItem[]) => Promise<unknown>;
  saving?: boolean;
  error?: string | null;
  alwaysEditing?: boolean;
  /** weitere Knöpfe in der Leiste, nur beim Bearbeiten (z. B. „Auf Vorlage zurücksetzen“) */
  actions?: ReactNode;
  /** Überschrift links in der Leiste; Anpassen dann als Zahnrad rechts daneben */
  heading?: ReactNode;
  /** Hinweis beim Bearbeiten (z. B. woher das Dashboard stammt) */
  editNote?: string;
  saveLabel?: string;
}) {
  const { width, containerRef } = useContainerWidth();
  const narrow = width > 0 && width < NARROW;
  const [draft, setDraft] = useState<WidgetItem[] | null>(alwaysEditing ? items : null);
  const [adding, setAdding] = useState(false);
  const editing = draft !== null && !narrow;
  const current = draft ?? items;
  const byId = new Map(catalog.map((c) => [c.id, c]));
  const shown = current.filter((i) => byId.has(i.widget));

  const update = (id: string, fn: (i: WidgetItem) => WidgetItem) =>
    setDraft((d) => (d ?? items).map((i) => (i.id === id ? fn(i) : i)));

  const save = async () => {
    await onSave(current);
    if (!alwaysEditing) setDraft(null);
    setAdding(false);
  };

  return (
    <div ref={containerRef} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        {heading && <div className="mr-auto min-w-0">{heading}</div>}
        {editing ? (
          <>
            <Button aria-expanded={adding} onClick={() => setAdding(!adding)}>
              <Plus size={15} aria-hidden="true" /> Widget hinzufügen
            </Button>
            <Button variant="primary" disabled={saving} onClick={() => void save().catch(() => undefined)}>
              {saving ? "Speichert …" : saveLabel}
            </Button>
            {!alwaysEditing && (
              <Button variant="ghost" onClick={() => (setDraft(null), setAdding(false))}>
                Abbrechen
              </Button>
            )}
            {actions}
          </>
        ) : narrow ? (
          !heading && <span className="text-[12.5px] text-muted">Anpassen ist auf größeren Bildschirmen möglich.</span>
        ) : (
          <IconButton label="Dashboard anpassen" onClick={() => setDraft(items)}>
            <Settings2 size={17} aria-hidden="true" />
          </IconButton>
        )}
      </div>
      {editing && editNote && <p className="m-0 -mt-2 text-[12.5px] text-muted">{editNote}</p>}
      <ErrorBox message={error} />

      {editing && adding && (
        <CatalogPanel
          catalog={catalog}
          onAdd={(w) => setDraft((d) => [...(d ?? items), newItem(w, d ?? items)])}
          onClose={() => setAdding(false)}
        />
      )}

      {shown.length === 0 && (
        <Card>
          <p className="m-0 text-muted">
            Noch keine Widgets. {editing ? "Über „Widget hinzufügen“ auswählen." : "Über „Anpassen“ hinzufügen."}
          </p>
        </Card>
      )}

      {narrow ? (
        <div className="flex flex-col gap-4">
          {shown
            .toSorted((a, b) => a.y - b.y || a.x - b.x)
            .map((i) => (
              <div key={i.id} style={{ minHeight: i.h * ROW_HEIGHT }} className="flex">
                <WidgetFrame item={i} widget={byId.get(i.widget)!} editing={false} />
              </div>
            ))}
        </div>
      ) : (
        shown.length > 0 && (
          <ReactGridLayout
            width={width || 1200}
            layout={shown.map((i) => {
              const s = byId.get(i.widget)!.size;
              return { i: i.id, x: i.x, y: i.y, w: i.w, h: i.h, minW: s.minW, minH: s.minH, maxW: s.maxW, maxH: s.maxH };
            })}
            gridConfig={{ cols: COLS, rowHeight: ROW_HEIGHT, margin: [MARGIN, MARGIN], containerPadding: [0, 0] }}
            dragConfig={{ enabled: editing, handle: ".widget-drag" }}
            resizeConfig={{ enabled: editing, handles: ["se"] }}
            onLayoutChange={(layout) => {
              if (editing) setDraft((d) => mergeLayout(d ?? items, layout));
            }}
          >
            {shown.map((i) => (
              <div key={i.id} className="flex">
                <WidgetFrame
                  item={i}
                  widget={byId.get(i.widget)!}
                  editing={editing}
                  onRemove={() => setDraft((d) => (d ?? items).filter((x) => x.id !== i.id))}
                  onAdjust={(c) => update(i.id, (x) => adjust(x, byId.get(x.widget), c))}
                  onConfig={(config) => update(i.id, (x) => ({ ...x, config }))}
                />
              </div>
            ))}
          </ReactGridLayout>
        )
      )}
    </div>
  );
}

function WidgetFrame({
  item,
  widget,
  editing,
  onRemove,
  onAdjust,
  onConfig,
}: {
  item: WidgetItem;
  widget: CatalogWidget;
  editing: boolean;
  onRemove?: () => void;
  onAdjust?: (c: Change) => void;
  onConfig?: (config: Record<string, ConfigValue>) => void;
}) {
  const [panel, setPanel] = useState<"" | "settings" | "position">("");
  const Body = widget.Component;
  const config = withDefaults(widget, item.config);
  const titleId = `widget-${item.id}`;
  const toggle = (p: "settings" | "position") => setPanel(panel === p ? "" : p);
  const icon = "p-1 text-faint hover:text-accent";

  return (
    <section
      aria-labelledby={titleId}
      className={`flex min-w-0 flex-1 flex-col overflow-hidden border bg-card ${
        editing ? "border-accent/50" : "border-line"
      }`}
    >
      <header className="flex items-center gap-1.5 border-b border-line-soft px-4 py-2.5">
        {editing && (
          <span className="widget-drag cursor-grab text-faint" title="Zum Verschieben ziehen" aria-hidden="true">
            <GripVertical size={15} />
          </span>
        )}
        <h2 id={titleId} className="m-0 min-w-0 flex-1 truncate text-[13.5px] font-semibold">
          {widget.title}
        </h2>
        {editing && (
          <>
            {widget.settings?.length ? (
              <button
                type="button"
                className={icon}
                aria-label={`Einstellungen: ${widget.title}`}
                aria-expanded={panel === "settings"}
                onClick={() => toggle("settings")}
              >
                <Settings2 size={15} aria-hidden="true" />
              </button>
            ) : null}
            <button
              type="button"
              className={icon}
              aria-label={`Position und Größe: ${widget.title}`}
              aria-expanded={panel === "position"}
              onClick={() => toggle("position")}
            >
              <Move size={15} aria-hidden="true" />
            </button>
            <button type="button" className={icon} aria-label={`Entfernen: ${widget.title}`} onClick={onRemove}>
              <X size={15} aria-hidden="true" />
            </button>
          </>
        )}
      </header>
      {editing && panel === "position" && onAdjust && <PositionPanel title={widget.title} onAdjust={onAdjust} />}
      <div className="min-h-0 flex-1 overflow-auto px-4 py-3">
        {editing && panel === "settings" && onConfig ? (
          <SettingsForm
            widget={widget}
            config={config}
            onApply={(c) => {
              onConfig(c);
              setPanel("");
            }}
            onCancel={() => setPanel("")}
          />
        ) : (
          <WidgetBoundary>
            <Suspense fallback={<p className="m-0 text-muted">Lädt …</p>}>
              <Body config={config} w={item.w} h={item.h} />
            </Suspense>
          </WidgetBoundary>
        )}
      </div>
    </section>
  );
}

/** Verschieben und Größe per Tastatur (Alternative zum Ziehen). */
function PositionPanel({ title, onAdjust }: { title: string; onAdjust: (c: Change) => void }) {
  const btn = "inline-flex items-center gap-1 border border-line bg-head px-2 py-1 text-[12px] text-text hover:border-accent";
  const moves: [string, Change, ReactNode][] = [
    ["Nach links", { x: -1 }, <ArrowLeft key="l" size={13} aria-hidden="true" />],
    ["Nach rechts", { x: 1 }, <ArrowRight key="r" size={13} aria-hidden="true" />],
    ["Nach oben", { y: -1 }, <ArrowUp key="u" size={13} aria-hidden="true" />],
    ["Nach unten", { y: 1 }, <ArrowDown key="d" size={13} aria-hidden="true" />],
  ];
  const sizes: [string, Change][] = [
    ["Schmaler", { w: -1 }],
    ["Breiter", { w: 1 }],
    ["Niedriger", { h: -1 }],
    ["Höher", { h: 1 }],
  ];
  return (
    <div role="group" aria-label={`Position und Größe: ${title}`} className="flex flex-wrap gap-1.5 border-b border-line-soft px-4 py-2">
      {moves.map(([label, c, icon]) => (
        <button key={label} type="button" className={btn} aria-label={label} title={label} onClick={() => onAdjust(c)}>
          {icon}
        </button>
      ))}
      {sizes.map(([label, c]) => (
        <button key={label} type="button" className={btn} onClick={() => onAdjust(c)}>
          {label}
        </button>
      ))}
    </div>
  );
}

function SettingsForm({
  widget,
  config,
  onApply,
  onCancel,
}: {
  widget: CatalogWidget;
  config: Record<string, ConfigValue>;
  onApply: (c: Record<string, ConfigValue>) => void;
  onCancel: () => void;
}) {
  const [values, setValues] = useState(config);
  const set = (key: string, v: ConfigValue) => setValues({ ...values, [key]: v });
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        onApply(values);
      }}
    >
      {widget.settings?.map((s) =>
        s.type === "boolean" ? (
          <Checkbox key={s.key} label={s.label} checked={!!values[s.key]} onChange={(e) => set(s.key, e.target.checked)} />
        ) : (
          <Field key={s.key} label={s.label}>
            {(id) =>
              s.type === "select" ? (
                <Select id={id} value={String(values[s.key] ?? "")} onChange={(e) => set(s.key, e.target.value)}>
                  {s.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              ) : s.type === "number" ? (
                <Input
                  id={id}
                  type="number"
                  min={s.min}
                  max={s.max}
                  value={String(values[s.key] ?? "")}
                  onChange={(e) => set(s.key, e.target.value === "" ? null : Number(e.target.value))}
                />
              ) : s.type === "date" ? (
                <Input id={id} type="date" value={String(values[s.key] ?? "")} onChange={(e) => set(s.key, e.target.value)} />
              ) : (
                <Input id={id} maxLength={200} value={String(values[s.key] ?? "")} onChange={(e) => set(s.key, e.target.value)} />
              )
            }
          </Field>
        ),
      )}
      <div className="flex gap-2">
        <Button type="submit" variant="primary">
          Übernehmen
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

function CatalogPanel({
  catalog,
  onAdd,
  onClose,
}: {
  catalog: CatalogWidget[];
  onAdd: (w: CatalogWidget) => void;
  onClose: () => void;
}) {
  return (
    <Card>
      <div className="mb-3 flex items-center justify-between gap-2">
        <CardTitle title="Widget hinzufügen" sub="Neue Widgets erscheinen unten und lassen sich dann verschieben." />
        <button type="button" className="p-1 text-faint hover:text-text" aria-label="Katalog schließen" onClick={onClose}>
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-3 p-0">
        {catalog.map((w) => (
          <li key={w.id} className="flex flex-col gap-2 border border-line-soft bg-head p-3">
            <span className="font-semibold">{w.title}</span>
            <span className="flex-1 text-[12.5px] text-muted">{w.description}</span>
            <Button className="self-start" aria-label={`Hinzufügen: ${w.title}`} onClick={() => onAdd(w)}>
              <Plus size={14} aria-hidden="true" /> Hinzufügen
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
