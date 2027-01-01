import { Link, type WidgetProps } from "@auvo/core";

import { useStats } from "./api";

/** Dashboard-Widget: ungelesene Mails im eigenen Postfach. */
export function UnreadWidget(_props: WidgetProps) {
  const { data } = useStats();
  if (!data) return <p className="m-0 text-muted">…</p>;
  return (
    <p className="m-0">
      <Link to="/posteingang" className="text-2xl font-semibold tabular-nums">
        {data.unread}
      </Link>{" "}
      <span className="text-muted">ungelesene Mails</span>
    </p>
  );
}
