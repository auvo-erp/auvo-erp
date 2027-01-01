import { Suspense, type FormEvent, useState } from "react";

import { can, useChangePassword, useMe } from "../../api/auth";
import { installedAccountCards } from "../../modules";
import { ApiError } from "../../api/http";
import { type ThemeChoice, useTheme } from "../../api/theme";
import { Button, ErrorBox, Field, Input, Segmented } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { InvitationsCard } from "./InvitationsCard";
import { MfaCard } from "./MfaCard";
import { SessionsCard } from "./SessionsCard";

export function Account() {
  const me = useMe().data;
  if (!me) return null;
  const cards = installedAccountCards().filter(
    (c) => me.modules.includes(c.module) && (!c.permission || can(me, c.permission)),
  );
  return (
    <div className="flex w-full flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Mein Konto</h1>
      <InvitationsCard />
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-4">
          <Card>
            <CardTitle title="Profil" />
            <dl className="mt-3 mb-0 grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-2.5">
              <dt className="text-muted">Name</dt>
              <dd className="m-0">{me.user.display_name}</dd>
              <dt className="text-muted">E-Mail</dt>
              <dd className="m-0 break-words">{me.user.email}</dd>
              <dt className="text-muted">Mandant</dt>
              <dd className="m-0">{me.tenant.name}</dd>
            </dl>
            <p className="mb-0 text-[12.5px] text-muted">Name und E-Mail ändert die Verwaltung.</p>
          </Card>
          <ThemeCard />
          <PasswordCard email={me.user.email} />
          <MfaCard me={me} />
        </div>
        <div className="flex flex-col gap-4">
          {cards.map((c) => (
            <div key={c.key} className="flex flex-1 flex-col [&>*]:flex-1">
              <Suspense fallback={null}>
                <c.Component />
              </Suspense>
            </div>
          ))}
        </div>
      </div>
      <SessionsCard />
    </div>
  );
}

const THEMES: { value: ThemeChoice; label: string }[] = [
  { value: "light", label: "Hell" },
  { value: "dark", label: "Dunkel" },
  { value: "system", label: "Wie Gerät" },
];

function ThemeCard() {
  const { choice, setTheme } = useTheme();
  return (
    <Card>
      <CardTitle title="Ansicht" sub="Wird im Konto gespeichert und gilt auf allen Geräten." />
      <div className="mt-3">
        <Segmented label="Ansicht" value={choice} options={THEMES} onChange={(v) => setTheme(v)} />
      </div>
    </Card>
  );
}

function PasswordCard({ email }: { email: string }) {
  const change = useChangePassword();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const [done, setDone] = useState(false);
  const err = change.error instanceof ApiError ? change.error : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setDone(false);
    if (next !== repeat) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    try {
      await change.mutateAsync({ current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setRepeat("");
      setDone(true);
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <Card>
      <CardTitle title="Passwort ändern" sub="Andere Geräte werden danach abgemeldet" />
      <form onSubmit={submit} className="mt-3 flex flex-col gap-3" noValidate>
        {/* Für Passwort-Manager: zugehöriger Benutzername */}
        <input type="text" autoComplete="username" value={email} readOnly hidden />
        {done && (
          <p role="status" className="m-0 border border-good bg-good-bg px-3.5 py-2.5 text-good-text">
            Passwort geändert.
          </p>
        )}
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <Field label="Aktuelles Passwort" error={err?.fields.current_password}>
          {(id) => <Input id={id} type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />}
        </Field>
        <Field label="Neues Passwort" hint="Mindestens 12 Zeichen" error={err?.fields.new_password}>
          {(id) => <Input id={id} type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />}
        </Field>
        <Field label="Neues Passwort wiederholen" error={mismatch ? "Die Passwörter stimmen nicht überein" : undefined}>
          {(id) => <Input id={id} type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />}
        </Field>
        <div className="flex justify-end">
          <Button variant="primary" type="submit" disabled={change.isPending || !current || !next}>
            Passwort ändern
          </Button>
        </div>
      </form>
    </Card>
  );
}
