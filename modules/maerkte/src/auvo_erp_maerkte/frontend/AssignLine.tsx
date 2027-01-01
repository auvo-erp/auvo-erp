import { useState } from "react";

import { Button, Checkbox, ErrorBox, formatMoney, formatNumber, Input, useCan, useMe } from "@auvo/core";

import { type Assignment, assignLine, errorText, type Line, useInvoiceSearch, useMarketMutation } from "./api";
import { ItemSearch } from "./ItemSearch";

/** Offene Zeile einem Artikel zuordnen oder ausdrücklich ohne Artikel lassen. */
export function AssignLine({ line, when }: { line: Line; when: string }) {
  const [same, setSame] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const assign = useMarketMutation(assignLine);
  const invoices = useMe().data?.modules.includes("rechnungen") ?? false;
  const canPay = useCan("rechnungen.payments") && invoices;
  const [deposit, setDeposit] = useState(line.name === "Anzahlung");
  // freie Beträge mit Beschreibung stehen jeder für etwas anderes
  const others = line.comment ? 0 : line.same_open;

  async function choose(body: Omit<Assignment, "same">) {
    setMessage(null);
    try {
      await assign.mutateAsync({ id: line.id, body: { ...body, same: body.assignment !== "deposit" && same && others > 0 } });
    } catch (err) {
      setMessage(errorText(err));
    }
  }

  return (
    <li className="flex flex-col gap-2 border-t border-line-soft py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div>
          {formatNumber(line.quantity)} × <b>{line.name}</b>
          {line.comment && <span className="text-muted"> · {line.comment}</span>}
          <div className="text-[12px] text-muted">{when}</div>
        </div>
        <span className="font-semibold tabular-nums">{formatMoney(line.amount)}</span>
      </div>
      <div className="flex flex-wrap items-start gap-2">
        <ItemSearch
          label={`Artikel für ${line.name} suchen`}
          disabled={assign.isPending}
          onSelect={(h) => void choose({ assignment: "item", item_id: h.id })}
        />
        <Button variant="ghost" disabled={assign.isPending} onClick={() => void choose({ assignment: "none", item_id: null })}>
          Ohne Artikel
        </Button>
        {canPay && (
          <Button variant="ghost" aria-expanded={deposit} onClick={() => setDeposit(!deposit)}>
            Anzahlung
          </Button>
        )}
      </div>
      {canPay && deposit && (
        <PickInvoice
          name={line.name}
          disabled={assign.isPending}
          onSelect={(id) => void choose({ assignment: "deposit", item_id: null, invoice_id: id })}
        />
      )}
      {others > 0 && (
        <Checkbox
          label={`auch für ${others === 1 ? "die andere offene Zeile" : `die ${others} anderen offenen Zeilen`} „${line.name}“`}
          checked={same}
          onChange={(e) => setSame(e.target.checked)}
        />
      )}
      <ErrorBox message={message} />
    </li>
  );
}

/** Offene Rechnung wählen, auf die der kassierte Betrag als Zahlung kommt. */
function PickInvoice({ name, disabled, onSelect }: { name: string; disabled: boolean; onSelect: (id: string) => void }) {
  const [q, setQ] = useState("");
  const { data, error } = useInvoiceSearch(q);
  return (
    <div className="flex flex-col gap-2 border border-line-soft p-3">
      <p className="m-0 text-[12.5px] text-muted">
        Zuerst aus dem Bestellzettel einen Auftrag und daraus die Abschlagsrechnung anlegen. Hier wird sie dann als bezahlt eingetragen; der Betrag zählt
        nicht mehr als Umsatz des Markts.
      </p>
      <Input
        type="search"
        aria-label={`Rechnung für ${name} suchen`}
        placeholder="Rechnung suchen: Nummer, Auftrag, Kunde …"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <ErrorBox message={error?.message} />
      {data?.length === 0 && <p className="m-0 text-muted">Keine offene Rechnung gefunden.</p>}
      <ul className="m-0 list-none p-0">
        {data?.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              disabled={disabled}
              className="flex w-full justify-between gap-3 px-2 py-2 text-left hover:bg-card-hover"
              onClick={() => onSelect(r.id)}
            >
              <span>
                <span className="font-mono text-[12px] text-muted">{r.number}</span> {r.party_name}
                {r.kind === "advance" && <span className="text-muted"> · Abschlag</span>}
                {r.order_number && <span className="text-muted"> · {r.order_number}</span>}
              </span>
              <span className="text-muted tabular-nums">offen {formatMoney(r.open_amount)}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
