import { Activity } from "lucide-react";
import type { ReactNode } from "react";

/** Rahmen für Anmelde- und Einladungsseite: zentrierte Karte mit Logo. */
export function AuthShell({ title, sub, children }: { title: string; sub?: ReactNode; children: ReactNode }) {
  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <div className="w-full max-w-[400px]">
        <div className="mb-6 flex items-center justify-center gap-2.5">
          <span className="inline-flex size-[34px] items-center justify-center rounded-full border-2 border-accent text-accent">
            <Activity size={18} strokeWidth={2.2} aria-hidden="true" />
          </span>
          <span className="text-base font-bold tracking-wide">AUVO ERP</span>
        </div>
        <section className="border border-line bg-card p-6">
          <h1 className="m-0 text-xl font-semibold tracking-tight">{title}</h1>
          {sub && <p className="mt-1 mb-0 text-muted">{sub}</p>}
          <div className="mt-5">{children}</div>
        </section>
      </div>
    </main>
  );
}
