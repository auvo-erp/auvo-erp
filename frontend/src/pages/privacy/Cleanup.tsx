import { Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { type CleanupKind, type CleanupResult, type Suggestion, useCleanup, useRunCleanup } from "../../api/privacy";
import { useDialog } from "../../components/dialog";
import { Button, Checkbox, ErrorBox } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";
import { formatDate } from "../../lines/calc";

const GROUPS: { kind: CleanupKind; title: string; sub: string; day: string }[] = [
  {
    kind: "locked",
    title: "Gesperrte Kunden, Frist abgelaufen",
    sub: "Keine Aufbewahrungspflicht mehr: Kunde und Belege verschwinden ganz.",
    day: "gesperrt bis",
  },
  {
    kind: "contact",
    title: "Kontakte ohne Auftrag",
    sub: "Seit Jahren kein Kontakt und nichts gekauft. Sie verschwinden ganz.",
    day: "letzter Kontakt",
  },
  {
    kind: "documents",
    title: "Alte Belege",
    sub: "Die Aufbewahrungsfrist ist vorbei. Der Kunde bleibt, die genannten Belege werden gelöscht. Behalte sie, solange ein Steuerbescheid offen ist oder das Finanzamt das Jahr prüft.",
    day: "neuester",
  },
];

const keyOf = (s: Suggestion) => `${s.kind}:${s.party_id}`;

/** Vorschläge nach den Fristen; gelöscht wird nur, was hier angehakt und bestätigt ist. */
export function Cleanup() {
  const [keepOffers, setKeepOffers] = useState(true);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<CleanupResult | null>(null);
  const { data, error, isFetching } = useCleanup(keepOffers);
  const run = useRunCleanup();
  const dialog = useDialog();
  const picked = data?.filter((s) => chosen.has(keyOf(s))) ?? [];

  function pick(list: Suggestion[], on: boolean) {
    setChosen((old) => {
      const next = new Set(old);
      for (const s of list) {
        if (on) next.add(keyOf(s));
        else next.delete(keyOf(s));
      }
      return next;
    });
  }

  async function submit() {
    const ok = await dialog.confirm({
      title: picked.length === 1 ? "Einen Eintrag endgültig löschen?" : `${picked.length} Einträge endgültig löschen?`,
      message: "Das lässt sich nicht rückgängig machen. Lade danach die Löschliste herunter.",
      confirmLabel: "Endgültig löschen",
      danger: true,
    });
    if (!ok) return;
    setResult(null);
    run.mutate(
      {
        keep_offers: keepOffers,
        items: picked.map(({ kind, party_id, fingerprint }) => ({ kind, party_id, fingerprint })),
      },
      {
        onSuccess: (r) => {
          setResult(r);
          setChosen(new Set());
        },
      },
    );
  }

  return (
    <>
      <Card>
        <CardTitle
          title="Aufräumen"
          sub="Das ERP schlägt vor, was nach deinen Fristen weg kann. Von selbst wird hier nichts gelöscht: Haken setzen, prüfen, bestätigen."
        />
        <div className="mt-3 flex flex-col gap-3">
          <Checkbox
            label="Alte Angebote ohne Auftrag 6 Jahre behalten"
            checked={keepOffers}
            onChange={(e) => setKeepOffers(e.target.checked)}
          />
          <ErrorBox message={error?.message ?? run.error?.message} />
          {result && (
            <div role="status">
              <p className="m-0 text-good-text">{result.done === 1 ? "1 Eintrag erledigt." : `${result.done} Einträge erledigt.`}</p>
              {result.failed.length > 0 && (
                <ul className="m-0 list-disc pl-5 text-warn-text">
                  {result.failed.map((f, n) => (
                    <li key={n}>
                      Kunde {f.number}: {f.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {!data && !error && <p className="m-0 text-muted">Wird geprüft …</p>}
          {data?.length === 0 && <p className="m-0 text-muted">Nichts aufzuräumen.</p>}
        </div>
      </Card>
      {GROUPS.map((g) => {
        const list = data?.filter((s) => s.kind === g.kind) ?? [];
        if (list.length === 0) return null;
        const all = list.every((s) => chosen.has(keyOf(s)));
        return (
          <Card key={g.kind}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <CardTitle title={`${g.title} (${list.length})`} sub={g.sub} />
              <Button variant="ghost" onClick={() => pick(list, !all)}>
                {all ? "Alle abwählen" : "Alle auswählen"}
              </Button>
            </div>
            <ul className="m-0 mt-2 list-none p-0">
              {list.map((s) => (
                <li key={keyOf(s)} className="border-b border-line-soft py-2.5 last:border-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <Checkbox label={`${s.number} ${s.name}`} checked={chosen.has(keyOf(s))} onChange={(e) => pick([s], e.target.checked)} />
                    <span className="text-[12.5px] text-muted">
                      {s.last_day ? `${g.day} ${formatDate(s.last_day)}` : "kein Vorgang bekannt, aus Dolibarr übernommen"}
                    </span>
                  </div>
                  <details className="mt-1 pl-6 text-[12.5px]">
                    <summary className="cursor-pointer text-muted">{s.items.length === 1 ? "1 Eintrag" : `${s.items.length} Einträge`}</summary>
                    <ul className="my-1 list-disc pl-5 text-soft">
                      {s.items.map((t, n) => (
                        <li key={n} className="break-words">
                          {t}
                        </li>
                      ))}
                    </ul>
                    <Link to={`/kunden/${s.party_id}`} className="text-accent underline">
                      Kundenakte öffnen
                    </Link>
                  </details>
                </li>
              ))}
            </ul>
          </Card>
        );
      })}
      {picked.length > 0 && (
        <div>
          <Button variant="danger" disabled={run.isPending || isFetching} onClick={submit}>
            <Trash2 size={15} aria-hidden="true" /> {run.isPending ? "Wird gelöscht …" : `Ausgewählte löschen (${picked.length})`}
          </Button>
        </div>
      )}
    </>
  );
}
