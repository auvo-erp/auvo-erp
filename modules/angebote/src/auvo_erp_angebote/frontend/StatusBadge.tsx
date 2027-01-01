import { Badge, type BadgeTone } from "@auvo/core";

import { type Status, statusLabel } from "./api";

const TONE: Record<Status | "expired", BadgeTone> = {
  draft: "neutral",
  open: "info",
  accepted: "good",
  declined: "warn",
  replaced: "cancelled",
  expired: "warn",
};

export function StatusBadge({ quote }: { quote: { status: Status; expired: boolean } }) {
  return <Badge tone={TONE[quote.expired ? "expired" : quote.status]}>{statusLabel(quote)}</Badge>;
}
