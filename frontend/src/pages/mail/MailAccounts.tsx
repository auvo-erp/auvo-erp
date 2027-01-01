import { Pencil, Plus, Send, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import { ApiError } from "../../api/http";
import {
  type MailAccount,
  type MailAccountInput,
  type Security,
  useDeleteMailAccount,
  useMailAccounts,
  usePurposes,
  useSaveMailAccount,
  useTestMail,
} from "../../api/mail";
import { Button, Checkbox, ErrorBox, Field, FieldAction, Input, Segmented, Select, Textarea, orNull } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

export function MailAccounts() {
  const accounts = useMailAccounts();
  const purposes = usePurposes();
  const [editing, setEditing] = useState<MailAccount | "new" | null>(null);
  const label = (key: string) => purposes.data?.find((p) => p.key === key)?.label ?? key;
  const free = purposes.data?.filter((p) => !accounts.data?.some((a) => a.purpose === p.key)) ?? [];

  return (
    <div className="flex flex-col gap-4">
      {editing ? (
        <AccountForm
          account={editing === "new" ? null : editing}
          purposes={editing === "new" ? free : purposes.data ?? []}
          onClose={() => setEditing(null)}
        />
      ) : (
        free.length > 0 && (
          <div>
            <Button variant="primary" onClick={() => setEditing("new")}>
              <Plus size={15} aria-hidden="true" /> Mailkonto anlegen
            </Button>
          </div>
        )
      )}
      {accounts.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {accounts.isError && <ErrorBox message={accounts.error.message} />}
      {accounts.data?.length === 0 && !editing && (
        <Card>
          <p className="m-0 text-muted">
            Noch kein Mailkonto. Ohne Konto werden Einladungen und Links nur angezeigt, nicht gesendet. Am besten zuerst
            ein Konto „Systemmails“ oder „Allgemein“ anlegen.
          </p>
        </Card>
      )}
      {accounts.data?.map((a) => (
        <AccountCard key={a.id} account={a} label={label(a.purpose)} onEdit={() => setEditing(a)} />
      ))}
    </div>
  );
}

function AccountCard({ account: a, label, onEdit }: { account: MailAccount; label: string; onEdit: () => void }) {
  const del = useDeleteMailAccount();
  const test = useTestMail(a.id);
  const [to, setTo] = useState("");

  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title={label} sub={`${a.from_name} <${a.from_address}>`} />
        <div className="flex gap-2">
          <Button variant="secondary" onClick={onEdit}>
            <Pencil size={15} aria-hidden="true" /> Bearbeiten
          </Button>
          <Button
            variant="ghost"
            aria-label={`Mailkonto ${label} löschen`}
            disabled={del.isPending}
            onClick={() => confirm(`Mailkonto „${label}“ löschen?`) && del.mutate(a.id)}
          >
            <Trash2 size={15} aria-hidden="true" />
          </Button>
        </div>
      </div>
      <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
        <dt className="text-muted">Server</dt>
        <dd className="m-0">
          {a.host}:{a.port} ({a.security === "ssl" ? "SSL/TLS" : "STARTTLS"})
        </dd>
        <dt className="text-muted">Anmeldung</dt>
        <dd className="m-0">
          {a.username ?? "ohne"}
          {a.username && (a.has_password ? ", Passwort hinterlegt" : ", kein Passwort")}
        </dd>
        {a.reply_to && (
          <>
            <dt className="text-muted">Antwort an</dt>
            <dd className="m-0">{a.reply_to}</dd>
          </>
        )}
        <dt className="text-muted">Status</dt>
        <dd className="m-0">{a.is_active ? "Aktiv" : "Ausgeschaltet"}</dd>
      </dl>
      <form
        className="flex flex-wrap items-start gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          test.mutate(to.trim());
        }}
      >
        <div className="min-w-[240px] flex-1">
          <Field label="Testmail senden an">
            {(id) => <Input id={id} type="email" value={to} onChange={(e) => setTo(e.target.value)} />}
          </Field>
        </div>
        <FieldAction>
          <Button variant="secondary" type="submit" disabled={!to.trim() || test.isPending}>
            <Send size={15} aria-hidden="true" /> {test.isPending ? "Sendet …" : "Testen"}
          </Button>
        </FieldAction>
      </form>
      {test.isSuccess && (
        <p role="status" className="m-0 text-good-text">
          Testmail wurde vom Server angenommen.
        </p>
      )}
      <ErrorBox message={test.error?.message} />
    </Card>
  );
}

const EMPTY: MailAccountInput = {
  purpose: "",
  host: "",
  port: 587,
  security: "starttls",
  username: "",
  password: "",
  from_name: "",
  from_address: "",
  reply_to: "",
  signature: "",
  is_active: true,
};

function AccountForm({
  account,
  purposes,
  onClose,
}: {
  account: MailAccount | null;
  purposes: { key: string; label: string }[];
  onClose: () => void;
}) {
  const save = useSaveMailAccount(account?.id ?? null);
  const [v, setV] = useState<MailAccountInput>(() =>
    account
      ? { ...account, username: account.username ?? "", reply_to: account.reply_to ?? "", signature: account.signature ?? "", password: "" }
      : { ...EMPTY, purpose: purposes[0]?.key ?? "" },
  );
  const [changePassword, setChangePassword] = useState(!account);
  // Neuer Server: Das gespeicherte Passwort ginge sonst dorthin, deshalb neu eingeben
  const moved =
    !!account?.has_password &&
    (v.host.trim() !== account.host || Number(v.port) !== account.port || v.security !== account.security);
  const err = save.error instanceof ApiError ? save.error : null;
  const set = <K extends keyof MailAccountInput>(k: K, value: MailAccountInput[K]) => setV((o) => ({ ...o, [k]: value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const body: Partial<MailAccountInput> = {
      host: v.host.trim(),
      port: Number(v.port),
      security: v.security,
      username: orNull(v.username ?? ""),
      from_name: v.from_name.trim(),
      from_address: v.from_address.trim(),
      reply_to: orNull(v.reply_to ?? ""),
      signature: orNull(v.signature ?? ""),
      is_active: v.is_active,
    };
    if (!account) body.purpose = v.purpose;
    if (changePassword) body.password = v.password || (account ? "" : null);
    else if (moved && v.password) body.password = v.password;
    try {
      await save.mutateAsync(body);
      onClose();
    } catch {
      /* angezeigt über err */
    }
  }

  return (
    <Card>
      <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
        <CardTitle
          title={account ? "Mailkonto bearbeiten" : "Mailkonto anlegen"}
          sub="Zugangsdaten deines Mailservers (SMTP). Das Passwort wird verschlüsselt gespeichert und nie wieder angezeigt."
        />
        <ErrorBox message={err && Object.keys(err.fields).length === 0 ? err.message : null} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Zweck *" error={err?.fields.purpose} hint="Ohne eigenes Konto wird „Allgemein“ verwendet">
            {(id) => (
              <Select id={id} value={v.purpose} disabled={!!account} onChange={(e) => set("purpose", e.target.value)}>
                {purposes.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <div className="flex flex-col gap-1.5">
            <span className="text-[12.5px] font-semibold text-muted">Verschlüsselung</span>
            <Segmented<Security>
              label="Verschlüsselung"
              value={v.security}
              onChange={(s) => setV((o) => ({ ...o, security: s, port: s === "ssl" ? 465 : 587 }))}
              options={[
                { value: "starttls", label: "STARTTLS (587)" },
                { value: "ssl", label: "SSL/TLS (465)" },
              ]}
            />
          </div>
          <Field label="Server *" error={err?.fields.host} hint="z. B. mail.example.com">
            {(id) => <Input id={id} value={v.host} onChange={(e) => set("host", e.target.value)} />}
          </Field>
          <Field label="Port *" error={err?.fields.port}>
            {(id) => (
              <Input id={id} type="number" min={1} max={65535} value={v.port} onChange={(e) => set("port", Number(e.target.value))} />
            )}
          </Field>
          <Field label="Benutzername" error={err?.fields.username}>
            {(id) => (
              <Input id={id} autoComplete="off" value={v.username ?? ""} onChange={(e) => set("username", e.target.value)} />
            )}
          </Field>
          <div className="flex flex-col gap-1.5">
            {account && !moved && (
              <Checkbox
                label={account.has_password ? "Passwort ändern" : "Passwort hinterlegen"}
                checked={changePassword}
                onChange={(e) => setChangePassword(e.target.checked)}
              />
            )}
            {(changePassword || moved) && (
              <Field label="Passwort" error={err?.fields.password} hint={moved ? "Nötig, weil der Server geändert ist" : account ? "Leer lassen = Passwort entfernen" : undefined}>
                {(id) => (
                  <Input
                    id={id}
                    type="password"
                    autoComplete="new-password"
                    value={v.password ?? ""}
                    onChange={(e) => set("password", e.target.value)}
                  />
                )}
              </Field>
            )}
          </div>
          <Field label="Absendername *" error={err?.fields.from_name} hint="z. B. Firmenname">
            {(id) => <Input id={id} value={v.from_name} onChange={(e) => set("from_name", e.target.value)} />}
          </Field>
          <Field label="Absenderadresse *" error={err?.fields.from_address}>
            {(id) => <Input id={id} type="email" value={v.from_address} onChange={(e) => set("from_address", e.target.value)} />}
          </Field>
          <Field label="Antworten an" error={err?.fields.reply_to} hint="Optional, falls Antworten woanders ankommen sollen">
            {(id) => <Input id={id} type="email" value={v.reply_to ?? ""} onChange={(e) => set("reply_to", e.target.value)} />}
          </Field>
          <FieldAction>
            <Checkbox label="Konto aktiv" checked={v.is_active} onChange={(e) => set("is_active", e.target.checked)} />
          </FieldAction>
        </div>
        <Field label="Signatur" error={err?.fields.signature} hint="Wird unter jede Mail dieses Kontos gesetzt">
          {(id) => <Textarea id={id} rows={4} value={v.signature ?? ""} onChange={(e) => set("signature", e.target.value)} />}
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
          <Button variant="primary" type="submit" disabled={save.isPending}>
            Speichern
          </Button>
        </div>
      </form>
    </Card>
  );
}
