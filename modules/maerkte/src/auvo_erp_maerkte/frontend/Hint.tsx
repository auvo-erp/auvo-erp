import type { ReactNode } from "react";

const TONES = {
  info: "border-info-line bg-info-bg text-blue",
  good: "border-good bg-good-bg text-good-text",
  warn: "border-warn bg-warn-bg text-warn-text",
};

/** Hinweis im Seitenfluss, auch mit Link. */
export function Hint({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return (
    <div role="status" className={`m-0 border px-3.5 py-2.5 ${TONES[tone]}`}>
      {children}
    </div>
  );
}
