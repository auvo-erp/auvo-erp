import { Component, type ReactNode, Suspense } from "react";

import { can, useMe } from "../api/auth";
import { installedPartyCards, type ModulePartyCard } from "../modules";
import { Card, CardTitle } from "./ui";

/** Fängt Fehler einer Modulkarte ab, damit die Kundenakte bedienbar bleibt. */
export class CardBoundary extends Component<{ module: string; children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <Card>
          <CardTitle title="Karte nicht verfügbar" sub={`Modul ${this.props.module}`} />
          <p role="alert" className="mb-0 text-warn-text">
            Diese Karte konnte nicht angezeigt werden: {this.state.error.message}
          </p>
        </Card>
      );
    }
    return this.props.children;
  }
}

/** Karten, die dieser Benutzer sieht: nur aktive Module und nur mit Recht. */
export function useVisiblePartyCards(cards?: ModulePartyCard[]): ModulePartyCard[] {
  const me = useMe().data;
  return (cards ?? installedPartyCards()).filter((c) => me?.modules.includes(c.module) && can(me, c.permission));
}

/** Karten der Module in der Kundenakte: nur aktive Module und nur mit Recht. */
export function ModulePartyCards({ partyId, cards }: { partyId: string; cards?: ModulePartyCard[] }) {
  const shown = useVisiblePartyCards(cards);
  if (shown.length === 0) return null;
  return (
    <>
      {shown.map(({ key, module, Component: CardComponent }) => (
        <CardBoundary key={key} module={module}>
          <Suspense fallback={<Card><p className="m-0 text-muted">Lädt …</p></Card>}>
            <CardComponent partyId={partyId} />
          </Suspense>
        </CardBoundary>
      ))}
    </>
  );
}
