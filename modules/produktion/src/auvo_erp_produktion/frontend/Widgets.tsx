import { Link, type WidgetProps } from "@auvo/core";

import { useOrders, useShortages } from "./api";

/** Dashboard-Widget: offene Produktionsaufträge. */
export function OpenOrdersWidget(_props: WidgetProps) {
  const { data } = useOrders("running");
  const planned = useOrders("planned");
  if (!data || !planned.data) return <p className="m-0 text-muted">…</p>;
  const total = data.length + planned.data.length;
  return (
    <p className="m-0">
      <Link to="/produktion" className="text-2xl font-semibold tabular-nums">{total}</Link>{" "}
      <span className="text-muted">offene Produktionsaufträge ({planned.data.length} geplant, {data.length} laufen)</span>
    </p>
  );
}

/** Dashboard-Widget: Materialmangel-Positionen. */
export function ShortagesWidget(_props: WidgetProps) {
  const { data } = useShortages();
  if (!data) return <p className="m-0 text-muted">…</p>;
  return (
    <p className="m-0">
      <Link to="/produktion/mangel" className="text-2xl font-semibold tabular-nums">{data.length}</Link>{" "}
      <span className="text-muted">Rohmaterialien mit Fehlmenge</span>
    </p>
  );
}
