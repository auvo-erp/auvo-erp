import { Badge, type BadgeTone } from "@auvo/core";

import { type Status, STATUS_LABEL } from "./api";

const TONE: Record<Status, BadgeTone> = { draft: "neutral", ordered: "info", partial: "accent", received: "good", cancelled: "cancelled" };

export function StatusBadge({ order }: { order: { status: Status; overdue: boolean } }) {
  return (
    <span className="inline-flex flex-wrap gap-1.5">
      <Badge tone={TONE[order.status]}>{STATUS_LABEL[order.status]}</Badge>
      {order.overdue && <Badge tone="warn">Überfällig</Badge>}
    </span>
  );
}
