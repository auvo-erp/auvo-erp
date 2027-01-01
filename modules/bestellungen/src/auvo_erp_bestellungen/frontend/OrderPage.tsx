import { ErrorBox, useParams } from "@auvo/core";

import { useOrder } from "./api";
import { DraftEditor } from "./DraftEditor";
import { PlacedOrder } from "./PlacedOrder";

/** Bestellung: Entwurf bearbeiten oder abgeschickte Bestellung verfolgen. */
export function OrderPage() {
  const { id } = useParams();
  const q = useOrder(id);
  if (!id) return <DraftEditor key="neu" existing={null} />;
  if (q.isLoading) return <p className="text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Bestellung nicht gefunden"} />;
  if (q.data.status === "draft") return <DraftEditor key={q.data.id} existing={q.data} />;
  return <PlacedOrder key={q.data.id} order={q.data} />;
}
