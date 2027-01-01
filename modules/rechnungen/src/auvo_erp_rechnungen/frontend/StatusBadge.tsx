import { type Status, STATUS_LABEL } from "./api";

const STYLE: Record<Status, string> = {
  draft: "border-line text-muted",
  open: "border-info-line text-blue",
  partial: "border-warn text-warn-text",
  paid: "border-good bg-good-bg text-good-text",
  cancelled: "border-line text-faint",
};

export function StatusBadge({ invoice }: { invoice: { status: Status; overdue: boolean } }) {
  return (
    <span className="inline-flex gap-1.5">
      <span className={`inline-block border px-2.5 py-0.5 text-[11.5px] font-semibold ${STYLE[invoice.status]}`}>
        {STATUS_LABEL[invoice.status]}
      </span>
      {invoice.overdue && (
        <span className="inline-block border border-warn bg-warn-bg px-2.5 py-0.5 text-[11.5px] font-semibold text-warn-text">
          Überfällig
        </span>
      )}
    </span>
  );
}
