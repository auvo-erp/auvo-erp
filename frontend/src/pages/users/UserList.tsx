import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link as RouterLink } from "react-router";

import { ApiError } from "../../api/http";
import { type Link, type UserItem, useInviteUser, useUsers } from "../../api/users";
import { Button, ErrorBox, Field, Input } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { LinkBox } from "./LinkBox";

const pill = (label: string, cls: string) => (
  <span className={`whitespace-nowrap border px-2 py-0.5 text-[11px] font-semibold ${cls}`}>{label}</span>
);

export function UserStatus({ user }: { user: UserItem }) {
  return (
    <div className="flex flex-wrap gap-1">
      {user.pending
        ? pill("Einladung offen", "border-accent text-accent bg-accent-bg")
        : !user.active
          ? pill("Gesperrt", "border-line text-muted")
          : !user.activated
            ? pill("Eingeladen", "border-accent text-accent bg-accent-bg")
            : pill("Aktiv", "border-good text-good-text bg-good-bg")}
      {user.mfa_enabled && pill("2FA", "border-line text-soft")}
      {user.locked && pill("Fehlversuche", "border-warn text-warn-text bg-warn-bg")}
    </div>
  );
}

export function UserList() {
  const { data, isLoading, isError, error } = useUsers();
  const [open, setOpen] = useState(false);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Benutzer</h1>
          <p className="mt-1 mb-0 text-muted">Wer Zugang zu diesem Mandanten hat.</p>
        </div>
        <Button variant="primary" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          <Plus size={16} aria-hidden="true" /> Benutzer einladen
        </Button>
      </div>

      {open && <InviteCard onClose={() => setOpen(false)} />}

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className="w-full min-w-[680px] border-collapse text-[13px]">
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="px-4 py-2.5 font-semibold">NAME</th>
              <th className="px-3 py-2.5 font-semibold">E-MAIL</th>
              <th className="px-3 py-2.5 font-semibold">STATUS</th>
              <th className="px-4 py-2.5 font-semibold">LETZTE ANMELDUNG</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={4} className="px-4 py-5 text-muted">
                  Lädt …
                </td>
              </tr>
            )}
            {data?.map((u) => (
              <tr key={u.id} className="border-t border-line-soft hover:bg-card-hover">
                <td className="px-4 py-3">
                  <RouterLink to={`/system/benutzer/${u.id}`} className="font-semibold text-text no-underline hover:text-accent">
                    {u.display_name}
                  </RouterLink>
                </td>
                <td className="px-3 py-3 text-soft">{u.email}</td>
                <td className="px-3 py-3">
                  <UserStatus user={u} />
                </td>
                <td className="px-4 py-3 text-soft">
                  {u.last_login_at ? new Date(u.last_login_at).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function InviteCard({ onClose }: { onClose: () => void }) {
  const invite = useInviteUser();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [result, setResult] = useState<{ name: string; link: Link | null; pending: boolean; mail: boolean } | null>(
    null,
  );
  const err = invite.error instanceof ApiError ? invite.error : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await invite.mutateAsync({ email: email.trim(), display_name: name.trim() });
      setResult({ name: r.user.display_name, link: r.link, pending: r.pending, mail: r.mail_queued });
      setEmail("");
      setName("");
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle
        title="Benutzer einladen"
        sub="Die Einladung geht per Mail raus, wenn ein Mailkonto eingerichtet ist. Den Link bekommst du zusätzlich angezeigt."
      />
      {result &&
        (result.link ? (
          <LinkBox link={result.link} name={result.name} />
        ) : (
          <p role="status" className="m-0 text-good-text">
            {result.name} hat schon ein Konto und muss die Einladung nach der Anmeldung unter „Mein Konto“ annehmen
            (14 Tage gültig).{" "}
            {result.mail ? "Eine Mail ist unterwegs." : "Kein Mailkonto eingerichtet: bitte selbst Bescheid geben."}
          </p>
        ))}
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name *" error={err?.fields.display_name}>
            {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label="E-Mail *" error={err?.fields.email}>
            {(id) => <Input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} />}
          </Field>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Schließen
          </Button>
          <Button variant="primary" type="submit" disabled={invite.isPending || !email || !name}>
            Einladen
          </Button>
        </div>
      </form>
    </Card>
  );
}
