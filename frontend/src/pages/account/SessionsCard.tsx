import { LogOut } from "lucide-react";

import { useEndSession, useSessions } from "../../api/auth";
import { ErrorBox } from "../../components/form";
import { Card, CardTitle } from "../../components/ui";

const fmt = (iso: string) => new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });

/** Grobe, lesbare Beschreibung des Browsers aus dem User-Agent. */
function device(ua: string | null): string {
  if (!ua) return "Unbekanntes Gerät";
  const browser = /Edg\//.test(ua)
    ? "Edge"
    : /Firefox\//.test(ua)
      ? "Firefox"
      : /Chrome\//.test(ua)
        ? "Chrome"
        : /Safari\//.test(ua)
          ? "Safari"
          : "Browser";
  const os = /Windows/.test(ua)
    ? "Windows"
    : /Android/.test(ua)
      ? "Android"
      : /iPhone|iPad/.test(ua)
        ? "iOS"
        : /Mac OS X/.test(ua)
          ? "macOS"
          : /Linux/.test(ua)
            ? "Linux"
            : "";
  return os ? `${browser} unter ${os}` : browser;
}

export function SessionsCard() {
  const sessions = useSessions();
  const end = useEndSession();

  return (
    <Card className="flex flex-col gap-3 lg:col-span-2">
      <CardTitle title="Angemeldete Geräte" sub="Unbekanntes Gerät? Beenden und das Passwort ändern." />
      <ErrorBox message={sessions.error?.message ?? end.error?.message} />
      <ul className="m-0 list-none p-0">
        {sessions.data?.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-line-soft py-2.5 last:border-0">
            <div>
              <div className="font-semibold">
                {device(s.user_agent)}
                {s.current && <span className="ml-2 text-[11px] font-semibold text-accent">DIESES GERÄT</span>}
              </div>
              <div className="text-[12.5px] text-muted">
                {s.ip ?? "IP unbekannt"} · angemeldet {fmt(s.created_at)} · zuletzt aktiv {fmt(s.last_seen_at)}
                {s.remember && " · angemeldet bleiben"}
              </div>
            </div>
            {!s.current && (
              <button
                type="button"
                className="inline-flex cursor-pointer items-center gap-1.5 border border-line bg-transparent px-2.5 py-1.5 text-[12.5px] text-text hover:border-accent"
                disabled={end.isPending}
                onClick={() => end.mutate(s.id)}
              >
                <LogOut size={14} aria-hidden="true" /> Beenden
              </button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
