import type { ComponentType } from "react";
import { createBrowserRouter, RouterProvider } from "react-router";

import { Layout, PageLoading } from "./components/Layout";
import { RequireAuth } from "./components/RequireAuth";
import { TabSection } from "./components/sections";
import { installedModuleRoutes } from "./modules";
import { Activation, ActivationLegacy } from "./pages/auth/Activation";
import { Login } from "./pages/auth/Login";
import { PasswordForgot } from "./pages/auth/PasswordForgot";
import { MfaCode } from "./pages/mfa/MfaCode";

/**
 * Seite erst beim ersten Aufruf laden (eigene JS-Datei). Der Router lädt sie vor dem
 * Seitenwechsel; währenddessen zeigt das Layout einen Ladebalken.
 */
function lazyPage<M>(load: () => Promise<M>, pick: (m: M) => ComponentType) {
  return { lazy: async () => ({ Component: pick(await load()) }) };
}

// Anmeldung und Code-Eingabe sind sofort da, alles andere wird nachgeladen
const router = createBrowserRouter([
  // Öffentlich
  { path: "/anmelden", element: <Login /> },
  { path: "/aktivieren", element: <Activation /> },
  { path: "/aktivieren/:token", element: <ActivationLegacy /> },
  { path: "/passwort-vergessen", element: <PasswordForgot /> },
  // Angemeldet, aber zweiter Faktor fehlt noch (eigene Prüfung in der Seite)
  { path: "/anmelden/code", element: <MfaCode /> },
  {
    path: "/zwei-faktor-einrichten",
    hydrateFallbackElement: <PageLoading />,
    ...lazyPage(() => import("./pages/mfa/MfaSetupPage"), (m) => m.MfaSetupPage),
  },
  // Alles andere nur angemeldet
  {
    path: "/",
    hydrateFallbackElement: <PageLoading />,
    element: (
      <RequireAuth>
        <Layout />
      </RequireAuth>
    ),
    children: [
      { index: true, ...lazyPage(() => import("./pages/Dashboard"), (m) => m.Dashboard) },
      { path: "dashboard/:area", ...lazyPage(() => import("./pages/Dashboard"), (m) => m.AreaDashboard) },
      { path: "kunden", ...lazyPage(() => import("./pages/parties/PartyList"), (m) => m.PartyList) },
      { path: "lieferanten", ...lazyPage(() => import("./pages/parties/PartyList"), (m) => m.SupplierList) },
      { path: "kunden/neu", ...lazyPage(() => import("./pages/parties/PartyForm"), (m) => m.PartyForm) },
      { path: "kunden/:id", ...lazyPage(() => import("./pages/parties/PartyDetail"), (m) => m.PartyDetail) },
      { path: "kunden/:id/bearbeiten", ...lazyPage(() => import("./pages/parties/PartyForm"), (m) => m.PartyForm) },
      { path: "kunden/:id/mail", ...lazyPage(() => import("./pages/parties/PartyMailCompose"), (m) => m.PartyMailCompose) },
      { path: "kunden/:id/datenschutz", ...lazyPage(() => import("./pages/privacy/PartyPrivacy"), (m) => m.PartyPrivacy) },
      { path: "kunden/:id/brief", ...lazyPage(() => import("./pages/parties/LetterCompose"), (m) => m.LetterCompose) },
      { path: "system/import", ...lazyPage(() => import("./pages/imports/ImportPage"), (m) => m.ImportPage) },
      { path: "system/module", ...lazyPage(() => import("./pages/Modules"), (m) => m.Modules) },
      { path: "system/module/:id", ...lazyPage(() => import("./pages/ModuleSettings"), (m) => m.ModuleSettings) },
      { path: "system/felder", ...lazyPage(() => import("./pages/fields/FieldList"), (m) => m.FieldList) },
      { path: "system/felder/neu", ...lazyPage(() => import("./pages/fields/FieldForm"), (m) => m.FieldForm) },
      { path: "system/felder/:id", ...lazyPage(() => import("./pages/fields/FieldForm"), (m) => m.FieldForm) },
      { path: "system/benutzer/:id", ...lazyPage(() => import("./pages/users/UserDetail"), (m) => m.UserDetail) },
      { path: "system/rollen/:id", ...lazyPage(() => import("./pages/access/RoleForm"), (m) => m.RoleForm) },
      { path: "system/gruppen/:id", ...lazyPage(() => import("./pages/access/GroupForm"), (m) => m.GroupForm) },
      {
        element: <TabSection section="team" />,
        children: [
          { path: "system/benutzer", ...lazyPage(() => import("./pages/users/UserList"), (m) => m.UserList) },
          { path: "system/rollen", ...lazyPage(() => import("./pages/access/RoleList"), (m) => m.RoleList) },
          { path: "system/gruppen", ...lazyPage(() => import("./pages/access/GroupList"), (m) => m.GroupList) },
          {
            path: "system/dashboard-vorlagen",
            ...lazyPage(() => import("./pages/settings/DashboardTemplates"), (m) => m.DashboardTemplates),
          },
        ],
      },
      {
        element: <TabSection section="company" />,
        children: [
          { path: "system/firma", ...lazyPage(() => import("./pages/settings/CompanySettings"), (m) => m.CompanySettings) },
          {
            path: "system/vorlagen",
            ...lazyPage(() => import("./pages/settings/DocumentTemplates"), (m) => m.DocumentTemplates),
          },
          {
            path: "system/briefvorlagen",
            ...lazyPage(() => import("./pages/settings/LetterTemplates"), (m) => m.LetterTemplates),
          },
          { path: "system/nummernkreise", ...lazyPage(() => import("./pages/settings/NumberRanges"), (m) => m.NumberRanges) },
        ],
      },
      { path: "system/protokoll", ...lazyPage(() => import("./pages/audit/AuditLog"), (m) => m.AuditLog) },
      { path: "system/datenschutz", ...lazyPage(() => import("./pages/privacy/PrivacyCenter"), (m) => m.PrivacyCenter) },
      { path: "system/email", ...lazyPage(() => import("./pages/mail/MailSettings"), (m) => m.MailSettings) },
      { path: "konto", ...lazyPage(() => import("./pages/account/Account"), (m) => m.Account) },
      // Seiten der Module (von `auvo-erp modules frontend` nach src/modules kopiert)
      ...installedModuleRoutes(),
      // Alles andere: Modul ohne eigene Oberfläche oder unbekannte Adresse
      { path: "*", ...lazyPage(() => import("./pages/ModulePage"), (m) => m.ModulePage) },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
