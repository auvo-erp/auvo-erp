import { Badge, type BadgeTone } from "@auvo/core";

import { type Status, STATUS_LABEL } from "./api";

const TONE: Record<Status, BadgeTone> = {
  draft: "neutral",
  confirmed: "info",
  in_progress: "accent",
  done: "good",
  cancelled: "cancelled",
};

export function StatusBadge({ order }: { order: { status: Status; invoiced_at?: string | null; partly_invoiced?: boolean } }) {
  return (
    <span className="inline-flex gap-1.5">
      <Badge tone={TONE[order.status]}>{STATUS_LABEL[order.status]}</Badge>
      {order.invoiced_at && <Badge tone="good">Abgerechnet</Badge>}
      {order.partly_invoiced && <Badge tone="info">Teilweise abgerechnet</Badge>}
    </span>
  );
}
