import {
  Activity,
  ChevronDown,
  ChevronRight,
  LogOut,
  Moon,
  PanelLeft,
  Star,
  Sun,
  UserRound,
} from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useNavigation } from "react-router";

import { useLogout, useMe, useSwitchTenant } from "../api/auth";
import { useHealth } from "../api/client";
import { toggleFavorite, useFavorites, useSaveFavorites } from "../api/preferences";
import { useSyncTheme, useTheme } from "../api/theme";
import { DemoBar } from "./DemoNotice";
import { GlobalSearch } from "./GlobalSearch";
import { ModuleSlot } from "./ModuleSlot";
import { activeArea, activeEntry, flatten, HOME, type NavEntry, resolveFavorites, useNavEntries } from "./navEntries";

/** Platzhalter, solange beim ersten Aufruf die Seite geladen wird. */
export function PageLoading() {
  return <p className="p-5 text-muted">Lädt …</p>;
}

const COLLAPSED_KEY = "auvo.nav.collapsed";

/**
 * Rahmen aller Seiten (seit 0.59): ganz links die Hauptbereiche als Symbole, daneben die Seiten
 * des aktiven Bereichs (ausblendbar, im Browser gespeichert), rechts Kopfzeile und Inhalt.
 */
export function Layout() {
  // Seiten werden beim ersten Aufruf nachgeladen (App.tsx, lazyPage)
  const loading = useNavigation().state === "loading";
  const { pathname } = useLocation();
  useSyncTheme();
  const mainRef = useRef<HTMLElement>(null);
  const shownPath = useRef(pathname);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSED_KEY) === "1");
  // Nur der Inhalt scrollt (ab md): beim Seitenwechsel nach oben, wie sonst der Browser
  useEffect(() => {
    if (shownPath.current === pathname) return;
    shownPath.current = pathname;
    if (mainRef.current) mainRef.current.scrollTop = 0;
  }, [pathname]);

  const collapse = (value: boolean) => {
    localStorage.setItem(COLLAPSED_KEY, value ? "1" : "0");
    setCollapsed(value);
  };

  return (
    <div className="flex min-h-full flex-col md:h-dvh md:min-h-0 md:flex-row">
      {loading && (
        <div role="progressbar" aria-label="Seite lädt" className="fixed inset-x-0 top-0 z-50 h-0.5 animate-pulse bg-accent" />
      )}
      <AreaRail onSelect={() => collapse(false)} />
      {!collapsed && <Sidebar />}
      <div className="flex min-w-0 flex-1 flex-col md:min-h-0">
        <DemoBar />
        <Header collapsed={collapsed} onToggle={() => collapse(!collapsed)} />
        <main ref={mainRef} className="min-w-0 flex-1 p-5 md:min-h-0 md:overflow-y-auto md:px-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

function Header({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const health = useHealth();
  const live = health.data?.status === "ok";
  // ok → LIVE · API läuft, Datenbank fehlt → EINGESCHRÄNKT · API nicht erreichbar → OFFLINE
  const label = health.isLoading ? "…" : live ? "LIVE" : health.isSuccess ? "EINGESCHRÄNKT" : "OFFLINE";
  const toggleLabel = collapsed ? "Untermenü einblenden" : "Untermenü ausblenden";

  return (
    <header className="relative z-40 flex min-h-[60px] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft bg-panel px-3 py-2 md:pr-6">
      <button
        type="button"
        aria-label={toggleLabel}
        aria-expanded={!collapsed}
        title={toggleLabel}
        onClick={onToggle}
        className="inline-flex size-10 items-center justify-center text-muted hover:bg-card-hover hover:text-text"
      >
        <PanelLeft size={19} aria-hidden="true" />
      </button>
      <PagePath />

      <div className="ml-auto flex flex-wrap items-center gap-2 sm:gap-3">
        {/* Platz für Module (seit 0.74), z. B. die laufende Stoppuhr; `id` ist leer */}
        <ModuleSlot slot="core.header" id="" fallback={null} />
        <GlobalSearch />
        <span
          title={health.data ? `API ${health.data.version}, Datenbank: ${health.data.database}` : ""}
          className={`inline-flex items-center gap-1.5 border px-3 py-1.5 text-xs font-semibold ${
            live ? "border-good bg-good-bg text-good-text" : "border-warn bg-warn-bg text-warn-text"
          }`}
        >
          <span className={`size-[7px] rounded-full ${live ? "bg-good" : "bg-warn"}`} />
          {label}
        </span>
        <TenantSwitch />
        <ThemeButton />
        <UserMenu />
      </div>
    </header>
  );
}

/** Wo bin ich? Bereich › Seite, dahinter der Stern zum Anheften der Seite. */
function PagePath() {
  const { areas, all } = useNavEntries();
  const { pathname } = useLocation();
  const area = activeArea(areas, pathname);
  const entry = activeEntry(all, pathname);
  if (!entry) return null;
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <nav aria-label="Seitenpfad" className="flex min-w-0 items-center gap-1.5">
        {area && (
          <>
            <Link to={area.dashboard.to} className="text-muted no-underline hover:text-text">
              {area.label}
            </Link>
            <ChevronRight size={14} aria-hidden="true" className="shrink-0 text-faint" />
          </>
        )}
        <Link to={entry.to} className="truncate font-semibold text-text no-underline hover:text-accent">
          {entry.label}
        </Link>
      </nav>
      <FavoriteButton entry={entry} className="size-10" size={16} />
    </div>
  );
}

/** Seite anheften oder lösen; Favoriten liegen je Benutzer auf dem Server. */
function FavoriteButton({ entry, className, size }: { entry: NavEntry; className: string; size: number }) {
  const favorites = useFavorites();
  const saveFavorites = useSaveFavorites();
  const favorite = favorites.includes(entry.to);
  const action = favorite ? `Aus Favoriten entfernen: ${entry.label}` : `Zu Favoriten hinzufügen: ${entry.label}`;
  return (
    <button
      type="button"
      aria-label={action}
      aria-pressed={favorite}
      title={action}
      onClick={() => saveFavorites.mutate(toggleFavorite(favorites, entry.to))}
      className={`inline-flex shrink-0 items-center justify-center text-faint hover:text-accent ${className}`}
    >
      <Star size={size} aria-hidden="true" className={favorite ? "fill-current text-accent" : ""} />
    </button>
  );
}

/**
 * Hauptbereiche ganz links, nur Symbole (seit 0.59, vorher in der Kopfzeile): oben das
 * Haupt-Dashboard, unten die Einstellungen. Ein Klick öffnet das Dashboard des Bereichs und
 * blendet das Untermenü ein. Der Name steht für Screenreader im Link und erscheint bei Maus und
 * Tastaturfokus als Tooltip; der liegt fest über der Seite, damit die Leiste scrollen kann.
 */
function AreaRail({ onSelect }: { onSelect: () => void }) {
  const { areas } = useNavEntries();
  const { pathname } = useLocation();
  const [tip, setTip] = useState<{ label: string; top: number; left: number } | null>(null);
  const current = activeArea(areas, pathname);
  const links = [
    { key: "main", label: HOME.label, icon: HOME.icon, to: HOME.to, on: pathname === HOME.to, count: 0 },
    ...areas.map((a) => ({ key: a.key, label: a.label, icon: a.icon, to: a.dashboard.to, on: a === current, count: flatten(a.entries).reduce((n, e) => n + (e.count ?? 0), 0) })),
  ];
  const show = (el: HTMLElement, label: string) => {
    const r = el.getBoundingClientRect();
    setTip({ label, top: r.top + r.height / 2, left: r.right + 4 });
  };
  const hide = () => setTip(null);

  return (
    <nav aria-label="Hauptbereiche" className="nav-surface flex shrink-0 items-center overflow-x-auto bg-rail md:w-[68px] md:flex-col md:overflow-x-hidden md:overflow-y-auto">
      <Link to="/" aria-label="AUVO ERP – Dashboard" className="flex h-[60px] w-[68px] shrink-0 items-center justify-center">
        <span className="inline-flex size-[34px] items-center justify-center rounded-full border-2 border-accent text-accent">
          <Activity size={18} strokeWidth={2.2} aria-hidden="true" />
        </span>
      </Link>
      <ul className="m-0 flex list-none p-0 md:w-full md:flex-1 md:flex-col md:pb-2">
        {links.map((a) => {
          const Icon = a.icon;
          return (
            <li key={a.key} className={a.key === "system" ? "md:mt-auto" : ""}>
              <Link
                to={a.to}
                aria-current={a.on ? "true" : undefined}
                onClick={() => {
                  hide();
                  onSelect();
                }}
                onMouseEnter={(e) => show(e.currentTarget, a.label)}
                onMouseLeave={hide}
                onFocus={(e) => show(e.currentTarget, a.label)}
                onBlur={hide}
                onKeyDown={(e) => {
                  if (e.key === "Escape") hide();
                }}
                className={`relative flex h-[52px] w-14 items-center justify-center no-underline -outline-offset-2 transition-colors md:w-full ${
                  a.on ? "bg-panel text-accent" : "text-faint hover:text-text"
                }`}
              >
                <Icon size={21} strokeWidth={1.8} aria-hidden="true" />
                <span className="sr-only">{a.label}</span>
                {a.count > 0 && (
                  <>
                    {" "}
                    <span className="absolute top-1.5 right-1.5 min-w-4 bg-accent px-1 text-center text-[11px] leading-4 font-semibold text-accent-ink tabular-nums md:right-3">
                      {a.count}
                    </span>
                  </>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
      {tip && (
        <div
          role="tooltip"
          style={{ top: tip.top, left: tip.left }}
          className="pointer-events-none fixed z-50 hidden -translate-y-1/2 bg-text px-3 py-1.5 text-[13px] font-semibold whitespace-nowrap text-bg shadow-lg md:block"
        >
          {tip.label}
        </div>
      )}
    </nav>
  );
}

/**
 * Untermenü: Name des aktiven Bereichs, sein Dashboard (auf dem Haupt-Dashboard dieses) und seine
 * Seiten, darunter die Favoriten.
 */
function Sidebar() {
  const { menu, areas, all } = useNavEntries();
  const { pathname } = useLocation();
  const favEntries = resolveFavorites(useFavorites(), all);
  const current = activeEntry(all, pathname);
  const area = activeArea(areas, pathname);

  const item = (e: NavEntry, keyPrefix = "", toggle?: ReactNode) => (
    <NavItem key={keyPrefix + e.to} entry={e} toggle={toggle} active={e.to === current?.to} />
  );

  return (
    <nav
      aria-label="Hauptnavigation"
      className="nav-surface flex shrink-0 flex-col gap-1 border-r border-line-soft bg-panel px-3 pb-5 md:w-[248px] md:overflow-y-auto"
    >
      <div aria-hidden="true" className="flex h-[60px] shrink-0 items-center px-3 text-[18px] font-semibold tracking-tight">
        {area?.label ?? "AUVO ERP"}
      </div>
      {item(area ? area.dashboard : HOME)}

      {menu.isLoading && <p className="px-3 text-muted">Lädt …</p>}
      {menu.isError && <p className="px-3 text-warn-text">Menü nicht erreichbar</p>}
      {area && (
        <div role="group" aria-label={area.label} className="flex flex-col gap-1">
          {area.entries.map((e) =>
            e.children ? <NavBranch key={e.to} entry={e} currentTo={current?.to} render={item} /> : item(e),
          )}
        </div>
      )}

      {favEntries.length > 0 && (
        <NavGroup storageKey="auvo.nav.group.favoriten" label="Favoriten">
          {favEntries.map((e) => item(e, "fav:"))}
        </NavGroup>
      )}
    </nav>
  );
}

/** Einklappbarer Bereich mit Überschrift (Favoriten). Der Zustand bleibt im Browser gespeichert. */
function NavGroup({ storageKey, label, children }: { storageKey: string; label: string; children: ReactNode }) {
  const [open, setOpen] = useState(() => localStorage.getItem(storageKey) !== "closed");
  const id = `nav-${storageKey.replace(/\W/g, "-")}`;

  const toggle = () => {
    localStorage.setItem(storageKey, open ? "closed" : "open");
    setOpen(!open);
  };
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={toggle}
        className="flex items-center justify-between px-3 pt-6 pb-1.5 text-left text-[12.5px] font-semibold text-faint hover:text-muted"
      >
        {label}
        <ChevronDown size={14} aria-hidden="true" className={`transition-transform ${open ? "" : "-rotate-90"}`} />
      </button>
      {open && (
        <div id={id} className="flex flex-col gap-1">
          {children}
        </div>
      )}
    </>
  );
}

/**
 * Eintrag mit Unterpunkten (seit 0.39): Unterpunkte eingerückt darunter. Sie klappen auf, sobald
 * der Eintrag oder einer seiner Unterpunkte aktiv ist; der Pfeil klappt sie auch von Hand auf.
 */
function NavBranch({
  entry,
  currentTo,
  render,
}: {
  entry: NavEntry;
  currentTo: string | undefined;
  render: (e: NavEntry, keyPrefix?: string, toggle?: ReactNode) => ReactNode;
}) {
  const children = entry.children ?? [];
  const inBranch = currentTo === entry.to || children.some((c) => c.to === currentTo);
  const [open, setOpen] = useState(inBranch);
  const [lastInBranch, setLastInBranch] = useState(inBranch);
  if (inBranch !== lastInBranch) {
    // Zustand beim Rendern anpassen statt per useEffect (React-Empfehlung)
    setLastInBranch(inBranch);
    if (inBranch && !open) setOpen(true);
  }

  const id = `nav-sub-${entry.to.replace(/\W/g, "-")}`;
  const label = open ? `Unterpunkte von ${entry.label} zuklappen` : `Unterpunkte von ${entry.label} aufklappen`;
  return (
    <div className="flex flex-col gap-1">
      {render(
        entry,
        "",
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          aria-label={label}
          title={label}
          onClick={() => setOpen(!open)}
          className="p-1.5 text-faint hover:text-text"
        >
          <ChevronDown size={14} aria-hidden="true" className={`transition-transform ${open ? "" : "-rotate-90"}`} />
        </button>,
      )}
      {open && (
        <div id={id} className="ml-5 flex flex-col gap-0.5 border-l border-line pl-2">
          {children.map((c) => render(c))}
        </div>
      )}
    </div>
  );
}

function NavItem({
  entry,
  active,
  toggle,
}: {
  entry: NavEntry;
  /** Pfeil zum Auf- und Zuklappen der Unterpunkte */
  toggle?: ReactNode;
  active: boolean;
}) {
  const Icon = entry.icon;
  return (
    <div className="group flex items-center gap-0.5">
      <Link
        to={entry.to}
        aria-current={active ? "page" : undefined}
        className={`flex min-w-0 flex-1 items-center gap-3 px-3 py-2.5 no-underline transition-colors ${
          active ? "bg-accent font-semibold text-accent-ink" : "text-nav hover:bg-card hover:text-text"
        }`}
      >
        <Icon size={17} aria-hidden="true" className="shrink-0" />
        <span className="truncate">{entry.label}</span>
        {entry.count !== undefined && (
          <>
            {" "}
            <span
              className={`ml-auto min-w-5 px-1.5 text-center text-[12px] font-semibold tabular-nums ${
                active ? "" : "bg-accent text-accent-ink"
              }`}
            >
              {entry.count}
            </span>
          </>
        )}
      </Link>
      {toggle}
      <FavoriteButton entry={entry} size={14} className="p-1.5 opacity-0 group-hover:opacity-100 focus:opacity-100" />
    </div>
  );
}

/** Hell oder dunkel; „wie Gerät“ gibt es unter „Mein Konto“. */
function ThemeButton() {
  const { theme, setTheme } = useTheme();
  const label = theme === "light" ? "Dunkle Ansicht" : "Helle Ansicht";
  const Icon = theme === "light" ? Moon : Sun;
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={() => setTheme(theme === "light" ? "dark" : "light")}
      className="inline-flex size-10 items-center justify-center text-muted hover:bg-card-hover hover:text-text"
    >
      <Icon size={18} aria-hidden="true" />
    </button>
  );
}

/** Mandant wechseln, nur sichtbar bei Zugang zu mehreren Mandanten. */
function TenantSwitch() {
  const me = useMe().data;
  const switchTenant = useSwitchTenant();
  const navigate = useNavigate();
  if (!me || me.tenants.length < 2) return null;
  return (
    <select
      aria-label="Mandant"
      value={me.tenant.id}
      disabled={switchTenant.isPending}
      onChange={async (e) => {
        await switchTenant.mutateAsync(e.target.value);
        navigate("/");
      }}
      className="border border-line bg-head px-2.5 py-1.5 text-[13px] text-text"
    >
      {me.tenants.map((t) => (
        <option key={t.id} value={t.id}>
          {t.name}
        </option>
      ))}
    </select>
  );
}

function UserMenu() {
  const me = useMe().data;
  const logout = useLogout();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Schließen bei Klick außerhalb oder Escape
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!me) return null;
  const item = "flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-text no-underline hover:bg-card-hover";

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-2 border border-line bg-head px-3 py-1.5 text-[13px] font-semibold text-text hover:border-accent"
      >
        <UserRound size={15} aria-hidden="true" />
        <span className="max-w-[160px] truncate">{me.user.display_name}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-20 mt-2 w-60 border border-line bg-panel p-1.5 shadow-lg">
          <div className="px-3 py-2 text-[12px] text-muted">
            <div className="truncate">{me.user.email}</div>
            <div className="truncate">{me.tenant.name}</div>
          </div>
          <Link role="menuitem" to="/konto" className={item} onClick={() => setOpen(false)}>
            <UserRound size={15} aria-hidden="true" /> Mein Konto
          </Link>
          <button
            type="button"
            role="menuitem"
            className={item}
            onClick={async () => {
              setOpen(false);
              await logout.mutateAsync().catch(() => undefined);
              navigate("/anmelden", { replace: true });
            }}
          >
            <LogOut size={15} aria-hidden="true" /> Abmelden
          </button>
        </div>
      )}
    </div>
  );
}
