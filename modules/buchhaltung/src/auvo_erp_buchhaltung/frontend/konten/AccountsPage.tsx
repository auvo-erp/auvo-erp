import { Pencil, Plus } from "lucide-react";
import { useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  IconButton,
  Input,
  SearchBar,
  Segmented,
  Select,
  useCan,
  useSearchParams,
} from "@auvo/core";

import { type Account, type EurCode, GROUP_LABEL, type Group, useAccounts, useCreateAccount, useEurCodes, useResetAccount, useUpdateAccount } from "./api";

type GroupFilter = Group | "all";

function EurSelect({ id, value, onChange, codes, allowEmpty }: { id: string; value: string; onChange: (v: string) => void; codes: EurCode[]; allowEmpty?: string }) {
  const groups = [...new Set(codes.map((c) => c.group))];
  return (
    <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      {allowEmpty !== undefined ? <option value="">{allowEmpty}</option> : <option value="">Bitte wählen …</option>}
      {groups.map((g) => (
        <optgroup key={g} label={codes.find((c) => c.group === g)?.group_label}>
          {codes
            .filter((c) => c.group === g)
            .map((c) => (
              <option key={c.code} value={c.code}>
                {c.label}
              </option>
            ))}
        </optgroup>
      ))}
    </Select>
  );
}

function NewAccount({ codes, onDone }: { codes: EurCode[]; onDone: () => void }) {
  const create = useCreateAccount();
  const [number, setNumber] = useState("");
  const [label, setLabel] = useState("");
  const [eur, setEur] = useState("");
  const fields = create.error instanceof ApiError ? create.error.fields : {};
  return (
    <Card>
      <CardTitle title="Eigenes Konto" sub="Für Ausgaben oder Einnahmen, die der Kontenrahmen nicht abdeckt" />
      <form
        className="mt-3 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate({ number: number.trim(), label: label.trim(), eur_code: eur }, { onSuccess: onDone });
        }}
      >
        <div className="grid gap-3 md:grid-cols-[140px_1fr_1fr]">
          <Field label="Kontonummer" error={fields.number} hint="4 bis 8 Ziffern">
            {(id) => <Input id={id} value={number} inputMode="numeric" onChange={(e) => setNumber(e.target.value)} />}
          </Field>
          <Field label="Bezeichnung" error={fields.label}>
            {(id) => <Input id={id} value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} />}
          </Field>
          <Field label="EÜR-Zuordnung" error={fields.eur_code}>
            {(id) => <EurSelect id={id} value={eur} onChange={setEur} codes={codes} />}
          </Field>
        </div>
        {create.error && Object.keys(fields).length === 0 && <ErrorBox message={create.error.message} />}
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={create.isPending}>
            Anlegen
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Card>
  );
}

function AccountEditor({ account, codes, onDone }: { account: Account; codes: EurCode[]; onDone: () => void }) {
  const update = useUpdateAccount();
  const reset = useResetAccount();
  // Standardkonten: leer = wie im Kontenrahmen
  const [label, setLabel] = useState(account.label);
  const [eur, setEur] = useState(account.eur_code ?? "");
  const [hidden, setHidden] = useState(account.hidden);
  const fields = update.error instanceof ApiError ? update.error.fields : {};
  const std = account.own ? null : codes.find((c) => c.code === account.standard_eur_code);
  return (
    <Card>
      <CardTitle
        title={`Konto ${account.number}${account.own ? " (eigenes Konto)" : ""}`}
        sub={account.own ? undefined : `Im Kontenrahmen: ${account.standard_label} · ${std?.label ?? "–"}`}
      />
      <form
        className="mt-3 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          update.mutate({ number: account.number, label: label.trim() || null, eur_code: eur || null, hidden }, { onSuccess: onDone });
        }}
      >
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Bezeichnung" error={fields.label}>
            {(id) => <Input id={id} value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} />}
          </Field>
          <Field label="EÜR-Zuordnung" error={fields.eur_code}>
            {(id) => <EurSelect id={id} value={eur} onChange={setEur} codes={codes} allowEmpty={account.own ? undefined : "Wie im Kontenrahmen"} />}
          </Field>
        </div>
        <Checkbox label="Ausblenden (wird nicht mehr zur Auswahl angeboten, bestehende Kontierungen bleiben)" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />
        {(update.error || reset.error) && Object.keys(fields).length === 0 && <ErrorBox message={(update.error ?? reset.error)?.message} />}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={update.isPending}>
            Speichern
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Abbrechen
          </Button>
          {account.changed && (
            <Button type="button" variant="ghost" className="ml-auto" disabled={reset.isPending} onClick={() => reset.mutate(account.number, { onSuccess: onDone })}>
              Auf Kontenrahmen zurücksetzen
            </Button>
          )}
        </div>
      </form>
    </Card>
  );
}

export function AccountsPage() {
  const canManage = useCan("buchhaltung.konten.manage");
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const group = (params.get("gruppe") as Group | null) ?? undefined;
  const hidden = params.get("ausgeblendet") === "1";
  const changed = params.get("angepasst") === "1";
  const [editing, setEditing] = useState<string | "new" | null>(null);
  const codes = useEurCodes().data ?? [];

  function update(key: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value === null) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  }

  const { data, isLoading, isError, error, isFetching } = useAccounts({
    q: q || undefined,
    group,
    hidden: hidden || undefined,
    changed: changed || undefined,
  });
  const current = editing && editing !== "new" ? data?.find((a) => a.number === editing) : undefined;
  const groupOptions: { value: GroupFilter; label: string }[] = [
    { value: "all", label: "Alle" },
    ...(Object.keys(GROUP_LABEL) as Group[]).map((g) => ({ value: g, label: GROUP_LABEL[g] })),
  ];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="m-0 text-xl font-semibold tracking-tight">Konten</h1>
          <p className="mt-1 mb-0 text-muted">Kontenrahmen SKR03 mit Zuordnung zur EÜR{data ? ` · ${data.length} Konten` : ""}</p>
        </div>
        {canManage && editing !== "new" && (
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus size={16} aria-hidden="true" /> Eigenes Konto
          </Button>
        )}
      </div>

      {editing === "new" && <NewAccount codes={codes} onDone={() => setEditing(null)} />}
      {current && <AccountEditor key={current.number} account={current} codes={codes} onDone={() => setEditing(null)} />}

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBar value={q} onSearch={(v) => update("q", v || null)} label="Konten durchsuchen" placeholder="Nummer oder Bezeichnung …" />
        <Segmented label="Bereich" value={group ?? "all"} options={groupOptions} onChange={(v) => update("gruppe", v === "all" ? null : v)} />
        <div className="ml-auto flex flex-wrap gap-4 text-muted">
          <Checkbox label="Nur angepasste und eigene" checked={changed} onChange={(e) => update("angepasst", e.target.checked ? "1" : null)} />
          <Checkbox label="Ausgeblendete anzeigen" checked={hidden} onChange={(e) => update("ausgeblendet", e.target.checked ? "1" : null)} />
        </div>
      </div>

      <Card className="overflow-x-auto p-0">
        {isError && <p className="m-5 text-warn-text">{error.message}</p>}
        <table className={`w-full min-w-[640px] border-collapse text-[13px] ${isFetching ? "opacity-70" : ""}`}>
          <thead>
            <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
              <th className="w-24 px-4 py-2.5 font-semibold">KONTO</th>
              <th className="px-3 py-2.5 font-semibold">BEZEICHNUNG</th>
              <th className="px-3 py-2.5 font-semibold">EÜR</th>
              {canManage && (
                <th className="w-14 px-4 py-2.5">
                  <span className="sr-only">Aktionen</span>
                </th>
              )}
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
            {data?.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-muted">
                  Keine Treffer.
                </td>
              </tr>
            )}
            {data?.map((a) => (
              <tr key={a.number} className={`border-t border-line-soft hover:bg-card-hover ${a.hidden ? "text-faint" : ""}`}>
                <td className="px-4 py-2.5 font-mono text-[12.5px]">{a.number}</td>
                <td className="px-3 py-2.5">
                  <span className={a.hidden ? "" : "font-semibold"}>{a.label}</span>
                  {a.own && <span className="ml-2 border border-line px-2 py-0.5 text-[11px] text-muted">eigenes</span>}
                  {a.changed && <span className="ml-2 border border-line px-2 py-0.5 text-[11px] text-muted">angepasst</span>}
                  {a.hidden && <span className="ml-2 border border-line px-2 py-0.5 text-[11px] text-muted">ausgeblendet</span>}
                </td>
                <td className="px-3 py-2.5 text-muted">
                  {a.eur_label ?? "–"}
                  {a.group && <div className="text-[11.5px] text-faint">{GROUP_LABEL[a.group]}</div>}
                </td>
                {canManage && (
                  <td className="px-4 py-2 text-right">
                    <IconButton label={`Konto ${a.number} bearbeiten`} onClick={() => setEditing(a.number)}>
                      <Pencil size={15} aria-hidden="true" />
                    </IconButton>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
