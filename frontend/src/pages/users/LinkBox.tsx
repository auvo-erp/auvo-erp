import { Copy } from "lucide-react";
import { useState } from "react";

import type { Link } from "../../api/users";
import { Button } from "../../components/form";

/** Einmal-Link zum Weitergeben (falls die Mail nicht ankommt). Wird nur einmal angezeigt. */
export function LinkBox({ link, name }: { link: Link; name: string }) {
  const url = `${window.location.origin}${link.path}`;
  const [copied, setCopied] = useState(false);
  const expires = new Date(link.expires_at).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div role="status" className="flex flex-col gap-2 border border-accent bg-head p-3.5">
      <div className="font-semibold">
        {link.purpose === "activation" ? `Einladungslink für ${name}` : `Link für ein neues Passwort für ${name}`}
      </div>
      {link.mail_queued && (
        <p className="m-0 text-good-text">Per Mail unterwegs (Status unter System → E-Mail → Postausgang).</p>
      )}
      <p className="m-0 text-[12.5px] text-muted">
        {link.mail_queued ? "Falls die Mail nicht ankommt, den Link" : "Bitte"} auf sicherem Weg weitergeben. Gültig bis {expires}, nur einmal nutzbar. Der Link wird hier nur jetzt angezeigt.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 flex-1 break-all border border-line bg-bg px-2 py-1.5 text-[12.5px]">{url}</code>
        <Button variant="secondary" onClick={copy}>
          <Copy size={15} aria-hidden="true" /> {copied ? "Kopiert" : "Kopieren"}
        </Button>
      </div>
    </div>
  );
}
