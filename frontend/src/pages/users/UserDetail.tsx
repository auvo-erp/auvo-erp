import { KeyRound, LogOut, Lock, LockOpen, Mail, ShieldOff } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link as RouterLink, useNavigate, useParams } from "react-router";

import { useMe } from "../../api/auth";
import { ApiError } from "../../api/http";
import {
  type Link,
  useNewLink,
  useResetMfa,
  useRevokeSessions,
  useUpdateUser,
  useUser,
  useWithdrawInvitation,
} from "../../api/users";
import { Button, ErrorBox, Field, Input } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { LinkBox } from "./LinkBox";
import { UserStatus } from "./UserList";
import { HistoryCard } from "../audit/HistoryCard";
import { UserRoles } from "./UserRoles";

const fmt = (iso: string) => new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });

export function UserDetail() {
  const { id = "" } = useParams();
  const { data: u, isLoading, isError, error } = useUser(id);
  const me = useMe().data;
  const update = useUpdateUser(id);
  const newLink = useNewLink(id);
  const revoke = useRevokeSessions(id);
  const resetMfa = useResetMfa(id);
  const withdraw = useWithdrawInvitation(id);
  const navigate = useNavigate();
  const [link, setLink] = useState<Link | null>(null);
  const [revoked, setRevoked] = useState(false);
  // Eingaben nur, wenn geändert; sonst gilt der Wert vom Server
  const [nameEdit, setName] = useState<string | null>(null);
  const [emailEdit, setEmail] = useState<string | null>(null);
  const err = update.error instanceof ApiError ? update.error : null;

  if (isLoading) return <p className="text-muted">Lädt …</p>;
  if (isError || !u) return <ErrorBox message={error?.message ?? "Nicht gefunden"} />;
  const self = me?.user.id === u.id;
  // Grenzen der Verwaltung: Die API entscheidet, hier wird nur ausgeblendet und erklärt
  const stronger = !self && u.foreign_permissions.length > 0;
  const shared = !u.may_manage_account;
  const canAccount = !stronger && !shared;
  const name = nameEdit ?? u.display_name;
  const email = emailEdit ?? u.email;

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      await update.mutateAsync({ display_name: name.trim(), email: email.trim() });
      // Ab jetzt wieder den Stand vom Server zeigen
      setName(null);
      setEmail(null);
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <div className="flex max-w-[1000px] flex-col gap-4">
      <div>
        <div className="text-[12.5px] text-muted">
          <RouterLink to="/system/benutzer" className="text-muted no-underline hover:text-text">
            Benutzer
          </RouterLink>{" "}
          / {u.display_name}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="m-0 text-xl font-semibold tracking-tight">{u.display_name}</h1>
          <UserStatus user={u} />
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle title="Stammdaten" />
          <form onSubmit={save} className="mt-3 flex flex-col gap-3" noValidate>
            <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
            <Field label="Name" error={err?.fields.display_name}>
              {(fid) => <Input id={fid} value={name} disabled={!canAccount} onChange={(e) => setName(e.target.value)} />}
            </Field>
            <Field label="E-Mail" error={err?.fields.email} hint="Gilt für alle Mandanten des Kontos">
              {(fid) => (
                <Input id={fid} type="email" value={email} disabled={!canAccount} onChange={(e) => setEmail(e.target.value)} />
              )}
            </Field>
            <div className="flex justify-end">
              <Button variant="primary" type="submit" disabled={update.isPending || !canAccount}>
                Speichern
              </Button>
            </div>
          </form>
        </Card>

        <Card className="flex flex-col gap-3">
          <CardTitle title="Zugang" />
          {u.pending && (
            <>
              <p className="m-0">
                Einladung offen{u.invite_expires_at && ` bis ${fmt(u.invite_expires_at)}`}. {u.display_name} hat schon ein
                Konto und nimmt die Einladung nach der Anmeldung unter „Mein Konto“ an. Rollen lassen sich schon jetzt
                vergeben.
              </p>
              <ErrorBox message={withdraw.error?.message} />
              <div>
                <Button
                  variant="danger"
                  disabled={withdraw.isPending}
                  onClick={async () => {
                    if (confirm(`Einladung von ${u.display_name} zurückziehen?`)) {
                      await withdraw.mutateAsync();
                      navigate("/system/benutzer");
                    }
                  }}
                >
                  Einladung zurückziehen
                </Button>
              </div>
            </>
          )}
          {!u.pending && stronger && (
            <p className="m-0 border border-line bg-head p-3 text-[12.5px] text-muted">
              {u.display_name} hat Rechte, die du nicht hast ({u.foreign_permissions.join(", ")}). Zugang, Passwort und
              Zwei-Faktor kann nur jemand mit mindestens diesen Rechten ändern.
            </p>
          )}
          {!u.pending && !stronger && shared && (
            <p className="m-0 border border-line bg-head p-3 text-[12.5px] text-muted">
              Das Konto gehört auch zu anderen Mandanten. Name, E-Mail, Passwort und Zwei-Faktor ändert {u.display_name}{" "}
              selbst (neues Passwort über „Passwort vergessen?“). Sperren und Sitzungen beenden wirkt nur in diesem
              Mandanten.
            </p>
          )}
          {link && <LinkBox link={link} name={u.display_name} />}
          {resetMfa.isSuccess && (
            <p role="status" className="m-0 text-good-text">
              Zwei-Faktor zurückgesetzt.
            </p>
          )}
          <ErrorBox message={resetMfa.error?.message ?? newLink.error?.message} />
          {revoked && (
            <p role="status" className="m-0 text-good-text">
              Alle Sitzungen in diesem Mandanten wurden beendet.
            </p>
          )}
          {!u.pending && !stronger && (
            <div className="flex flex-wrap gap-2">
              {canAccount && (
                <>
                  <Button
                    variant="secondary"
                    disabled={newLink.isPending}
                    onClick={async () => setLink(await newLink.mutateAsync(true).catch(() => null))}
                  >
                    <Mail size={15} aria-hidden="true" />{" "}
                    {u.activated ? "Neues Passwort per Mail" : "Einladung erneut senden"}
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={newLink.isPending}
                    onClick={async () => setLink(await newLink.mutateAsync(false).catch(() => null))}
                  >
                    <KeyRound size={15} aria-hidden="true" /> Nur Link anzeigen
                  </Button>
                </>
              )}
              <Button
                variant="ghost"
                disabled={revoke.isPending}
                onClick={async () => {
                  await revoke.mutateAsync();
                  setRevoked(true);
                }}
              >
                <LogOut size={15} aria-hidden="true" /> Alle Sitzungen beenden
              </Button>
              {!self && canAccount && u.mfa_enabled && (
                <Button
                  variant="ghost"
                  disabled={resetMfa.isPending}
                  onClick={() => {
                    if (
                      confirm(
                        `Zwei-Faktor für ${u.display_name} zurücksetzen? Alle Sitzungen werden beendet; bei der nächsten Anmeldung neu einrichten.`,
                      )
                    ) {
                      resetMfa.mutate();
                    }
                  }}
                >
                  <ShieldOff size={15} aria-hidden="true" /> Zwei-Faktor zurücksetzen
                </Button>
              )}
              {!self && (
                <Button
                  variant={u.active ? "danger" : "secondary"}
                  disabled={update.isPending}
                  onClick={() => {
                    if (!u.active || confirm(`${u.display_name} sperren? Alle Sitzungen werden beendet.`)) {
                      update.mutate({ active: !u.active });
                    }
                  }}
                >
                  {u.active ? <Lock size={15} aria-hidden="true" /> : <LockOpen size={15} aria-hidden="true" />}
                  {u.active ? "Sperren" : "Entsperren"}
                </Button>
              )}
            </div>
          )}
          <p className="m-0 text-[12.5px] text-muted">
            Ein neuer Link macht ältere offene Links ungültig. Gesperrte Benutzer können sich in diesem Mandanten nicht mehr anmelden.
          </p>
        </Card>
        <UserRoles userId={u.id} />
        <HistoryCard entityType="user" entityId={u.id} className="lg:col-span-2" />
      </div>
    </div>
  );
}
