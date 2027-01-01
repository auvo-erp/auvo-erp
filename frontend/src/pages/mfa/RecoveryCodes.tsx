import { Copy, Download } from "lucide-react";
import { useState } from "react";

import { Button } from "../../components/form";

/** Wiederherstellungscodes einmalig anzeigen: kopieren oder als Textdatei speichern. */
export function RecoveryCodes({ codes, email }: { codes: string[]; email: string }) {
  const [copied, setCopied] = useState(false);
  const text = `AuVo ERP – Wiederherstellungscodes für ${email}\nJeder Code gilt einmal.\n\n${codes.join("\n")}\n`;

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "auvo-erp-wiederherstellungscodes.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="flex flex-col gap-3 border border-warn bg-warn-bg p-3.5">
      <div className="font-semibold text-warn-text">Wiederherstellungscodes sicher aufbewahren</div>
      <p className="m-0 text-[12.5px]">
        Mit einem dieser Codes meldest du dich an, wenn das Handy fehlt. Jeder Code gilt einmal. Sie werden nur jetzt angezeigt.
      </p>
      <ul className="m-0 grid list-none grid-cols-2 gap-x-6 gap-y-1 p-0 font-mono text-[14px]">
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          onClick={async () => {
            await navigator.clipboard.writeText(text).catch(() => undefined);
            setCopied(true);
          }}
        >
          <Copy size={15} aria-hidden="true" /> {copied ? "Kopiert" : "Kopieren"}
        </Button>
        <Button variant="secondary" onClick={download}>
          <Download size={15} aria-hidden="true" /> Als Datei speichern
        </Button>
      </div>
    </div>
  );
}
