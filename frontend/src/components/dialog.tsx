import { createContext, type ReactNode, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from "react";

import { Button, Input } from "./form";

/**
 * Rückfragen im Leitstand-Design statt `window.confirm`/`alert`/`prompt` (seit 0.35):
 *
 *   const dialog = useDialog();
 *   if (!(await dialog.confirm({ title: "Entwurf löschen?", confirmLabel: "Löschen", danger: true }))) return;
 *   const reason = await dialog.prompt({ title: "Stornieren", label: "Grund", minLength: 3 });
 *   await dialog.alert({ title: "Nicht gebucht", message: err.message });
 *
 * Tastatur: Escape bricht ab, Enter bestätigt, Tab bleibt im Dialog; danach springt der Fokus
 * zurück. Ohne `DialogProvider` (z. B. in Tests einzelner Karten) gelten die Browser-Dialoge.
 */
export type ConfirmOptions = {
  title: string;
  message?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** gefährliche Aktion: Knopf rot, Fokus startet auf „Abbrechen“ */
  danger?: boolean;
};

export type PromptOptions = ConfirmOptions & {
  label: string;
  initial?: string;
  /** Mindestlänge nach Entfernen von Leerzeichen (Standard 1 = Pflicht) */
  minLength?: number;
  maxLength?: number;
};

export type AlertOptions = { title: string; message?: ReactNode; okLabel?: string };

export type Dialogs = {
  confirm: (o: ConfirmOptions) => Promise<boolean>;
  /** Text oder null bei Abbruch */
  prompt: (o: PromptOptions) => Promise<string | null>;
  alert: (o: AlertOptions) => Promise<void>;
};

type Request =
  | { kind: "confirm"; options: ConfirmOptions; resolve: (v: boolean) => void }
  | { kind: "prompt"; options: PromptOptions; resolve: (v: string | null) => void }
  | { kind: "alert"; options: AlertOptions; resolve: () => void };

function plain(message: ReactNode): string {
  return typeof message === "string" ? message : "";
}

const browserDialogs: Dialogs = {
  confirm: async (o) => window.confirm([o.title, plain(o.message)].filter(Boolean).join("\n\n")),
  prompt: async (o) => {
    const value = window.prompt([o.title, o.label].join("\n\n"), o.initial ?? "");
    return value === null || value.trim().length < (o.minLength ?? 1) ? null : value.trim();
  },
  alert: async (o) => window.alert([o.title, plain(o.message)].filter(Boolean).join("\n\n")),
};

const DialogContext = createContext<Dialogs | null>(null);

export function useDialog(): Dialogs {
  return useContext(DialogContext) ?? browserDialogs;
}

/** Stellt `useDialog()` bereit; einmal um die App (main.tsx). */
export function DialogProvider({ children }: { children: ReactNode }) {
  const [queue, setQueue] = useState<Request[]>([]);
  const push = useCallback((r: Request) => setQueue((q) => [...q, r]), []);
  const dialogs = useMemo<Dialogs>(
    () => ({
      confirm: (options) => new Promise((resolve) => push({ kind: "confirm", options, resolve })),
      prompt: (options) => new Promise((resolve) => push({ kind: "prompt", options, resolve })),
      alert: (options) => new Promise((resolve) => push({ kind: "alert", options, resolve })),
    }),
    [push],
  );
  const current = queue[0];
  const done = () => setQueue((q) => q.slice(1));
  return (
    <DialogContext.Provider value={dialogs}>
      {children}
      {current && <DialogBox key={queue.length} request={current} onDone={done} />}
    </DialogContext.Provider>
  );
}

function DialogBox({ request, onDone }: { request: Request; onDone: () => void }) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLButtonElement | HTMLInputElement | null>(null);
  const [text, setText] = useState(request.kind === "prompt" ? (request.options.initial ?? "") : "");
  const o = request.options;
  const danger = "danger" in o && !!o.danger;
  const min = request.kind === "prompt" ? (request.options.minLength ?? 1) : 0;
  const valid = request.kind !== "prompt" || text.trim().length >= min;

  function finish(ok: boolean) {
    if (request.kind === "confirm") request.resolve(ok);
    else if (request.kind === "prompt") request.resolve(ok ? text.trim() : null);
    else request.resolve();
    onDone();
  }

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    first.current?.focus();
    return () => before?.focus?.();
  }, []);

  const finishRef = useRef(finish);
  useEffect(() => {
    finishRef.current = finish;
  });
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        finishRef.current(false);
      } else if (e.key === "Tab" && box.current) {
        // Fokus im Dialog halten
        const items = [...box.current.querySelectorAll<HTMLElement>("button:not([disabled]), input")];
        if (items.length === 0) return;
        const i = items.indexOf(document.activeElement as HTMLElement);
        const next = e.shiftKey ? (i <= 0 ? items.length - 1 : i - 1) : i === items.length - 1 ? 0 : i + 1;
        e.preventDefault();
        items[next].focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  const confirmLabel = request.kind === "alert" ? (request.options.okLabel ?? "OK") : (request.options.confirmLabel ?? "OK");
  const cancelLabel = request.kind === "alert" ? null : (request.options.cancelLabel ?? "Abbrechen");

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
      <div
        ref={box}
        role={danger || request.kind === "alert" ? "alertdialog" : "dialog"}
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        aria-describedby={o.message ? `${id}-text` : undefined}
        className="flex w-full max-w-[460px] flex-col gap-4 border border-line bg-card p-5 shadow-2xl"
      >
        <h2 id={`${id}-title`} className="m-0 text-[16px] font-semibold">
          {o.title}
        </h2>
        {o.message && (
          <div id={`${id}-text`} className="text-[13.5px] text-muted">
            {o.message}
          </div>
        )}
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) finish(true);
          }}
        >
          {request.kind === "prompt" && (
            <label className="flex flex-col gap-1.5">
              <span className="text-[12.5px] font-semibold text-muted">{request.options.label}</span>
              <Input
                ref={(el) => {
                  first.current = el;
                }}
                value={text}
                maxLength={request.options.maxLength}
                onChange={(e) => setText(e.target.value)}
              />
            </label>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            {cancelLabel && (
              <Button
                variant="ghost"
                ref={(el) => {
                  if (danger && request.kind !== "prompt") first.current = el;
                }}
                onClick={() => finish(false)}
              >
                {cancelLabel}
              </Button>
            )}
            <Button
              type="submit"
              variant={danger ? "danger" : "primary"}
              disabled={!valid}
              ref={(el) => {
                if (!danger && request.kind !== "prompt") first.current = el;
              }}
            >
              {confirmLabel}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
