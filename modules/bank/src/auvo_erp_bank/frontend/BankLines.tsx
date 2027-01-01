import { ErrorBox, Link, Pagination, SearchBar, useCan, useListParams } from "@auvo/core";

import { LINES_PAGE, useAccounts, useLines } from "./api";
import { ImportCard } from "./ImportCard";
import { LineCard } from "./LineCard";

/** Offene Buchungen mit Vorschlägen; oben das Einlesen eines Auszugs. */
export function BankLines() {
  const canImport = useCan("bank.import");
  const list = useListParams();
  const q = list.get("q") ?? "";
  const lines = useLines("open", q, {}, list.offset);
  const accounts = useAccounts();

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Offene Buchungen</h1>
      {accounts.data?.length === 0 && (
        <p className="m-0 text-muted">
          Noch kein Konto angelegt. Unter{" "}
          <Link to="/bank/konten" className="text-blue">
            Konten
          </Link>{" "}
          das Geschäftskonto mit IBAN eintragen; darüber wird ein Auszug zugeordnet.
        </p>
      )}
      {canImport && <ImportCard />}
      <div className="flex items-center gap-3">
        <SearchBar
          value={q}
          onSearch={(v) => list.set({ q: v })}
          label="Offene Buchungen durchsuchen"
          placeholder="Gegenseite, Verwendungszweck …"
        />
        {lines.data && <span className="text-muted">{lines.data.total} offen</span>}
      </div>
      {lines.isError && <ErrorBox message={lines.error.message} />}
      {lines.isLoading && <p className="text-muted">Lädt …</p>}
      {lines.data?.items.length === 0 && <p className="m-0 text-muted">Keine offenen Buchungen.</p>}
      {lines.data?.items.map((line) => <LineCard key={line.id} line={line} />)}
      {lines.data && <Pagination offset={list.offset} limit={LINES_PAGE} total={lines.data.total} onChange={list.setOffset} />}
    </div>
  );
}
