import { Building2, FileUp, History, Mail, Puzzle, ShieldCheck, SlidersHorizontal, UsersRound } from "lucide-react";
import type { ComponentType } from "react";
import { NavLink, Outlet } from "react-router";

import { can, useMe } from "../api/auth";
import { TAB_BAR, tabStyle } from "./ui";

export type Tab = { to: string; label: string; permission: string };

export type Section = {
  key: string;
  label: string;
  icon: ComponentType<{ size?: number; "aria-hidden"?: boolean | "true" }>;
  /** Eine Seite oder mehrere als Tabs; der Menüeintrag führt zum ersten erlaubten Tab. */
  tabs: Tab[];
};

/** Bereiche unter „System“: zusammengehörige Seiten teilen sich einen Menüeintrag mit Tabs. */
export const SYSTEM_SECTIONS: Section[] = [
  {
    key: "team",
    label: "Benutzer & Rechte",
    icon: UsersRound,
    tabs: [
      { to: "/system/benutzer", label: "Benutzer", permission: "users.manage" },
      { to: "/system/gruppen", label: "Gruppen", permission: "users.manage" },
      { to: "/system/rollen", label: "Rollen & Rechte", permission: "roles.manage" },
      { to: "/system/dashboard-vorlagen", label: "Dashboard-Vorlagen", permission: "settings.manage" },
    ],
  },
  {
    key: "company",
    label: "Firma & Belege",
    icon: Building2,
    tabs: [
      { to: "/system/firma", label: "Firmendaten", permission: "settings.manage" },
      { to: "/system/vorlagen", label: "Dokumentvorlagen", permission: "settings.manage" },
      { to: "/system/briefvorlagen", label: "Briefvorlagen", permission: "settings.manage" },
      { to: "/system/nummernkreise", label: "Nummernkreise", permission: "settings.manage" },
    ],
  },
  { key: "mail", label: "E-Mail", icon: Mail, tabs: [{ to: "/system/email", label: "E-Mail", permission: "mail.manage" }] },
  {
    key: "fields",
    label: "Eigene Felder",
    icon: SlidersHorizontal,
    tabs: [{ to: "/system/felder", label: "Eigene Felder", permission: "fields.manage" }],
  },
  { key: "import", label: "Import", icon: FileUp, tabs: [{ to: "/system/import", label: "Import", permission: "system.import" }] },
  { key: "modules", label: "Module", icon: Puzzle, tabs: [{ to: "/system/module", label: "Module", permission: "system.modules" }] },
  {
    key: "audit",
    label: "Protokoll",
    icon: History,
    tabs: [{ to: "/system/protokoll", label: "Protokoll", permission: "audit.view" }],
  },
  {
    key: "privacy",
    label: "Datenschutz",
    icon: ShieldCheck,
    tabs: [{ to: "/system/datenschutz", label: "Datenschutz", permission: "privacy.manage" }],
  },
];

/** Tabs, die der angemeldete Benutzer sehen darf. */
export function useAllowedTabs(tabs: Tab[]): Tab[] {
  const me = useMe().data;
  return tabs.filter((t) => can(me, t.permission));
}

/** Liegt der Pfad in einem der Tabs (auch Unterseiten wie /system/benutzer/<id>)? */
export function inTabs(pathname: string, tabs: Tab[]): boolean {
  return tabs.some((t) => pathname === t.to || pathname.startsWith(`${t.to}/`));
}

/** Tab-Leiste aus Links: jeder Tab hat eine eigene Adresse, der aktive trägt aria-current. */
export function PageTabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  const allowed = useAllowedTabs(tabs);
  if (allowed.length < 2) return null;
  return (
    <nav aria-label={label} className={TAB_BAR}>
      {allowed.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end
          className={({ isActive }) => tabStyle(isActive)}
        >
          {t.label}
        </NavLink>
      ))}
    </nav>
  );
}

/** Rahmen für die Listen-Seiten eines Bereichs (Route mit Unterseiten): Tabs über der Seite. */
export function TabSection({ section }: { section: string }) {
  const def = SYSTEM_SECTIONS.find((s) => s.key === section)!;
  return (
    <div className="flex flex-col gap-4">
      <PageTabs label={def.label} tabs={def.tabs} />
      <Outlet />
    </div>
  );
}
