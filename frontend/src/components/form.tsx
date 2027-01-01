import type { AriaAttributes, ComponentProps, InputHTMLAttributes, ReactNode } from "react";
import { createContext, useContext, useId } from "react";

// Einzeilige Eingaben haben eine feste Höhe, damit Knöpfe daneben (FieldAction) bündig stehen
const lineHeight = "h-[38px]";
const control =
  "w-full border border-line bg-head px-3 py-2 text-text outline-none placeholder:text-faint " +
  "focus:border-accent aria-[invalid=true]:border-warn";

// Verbindet Eingabefelder in einem <Field> mit dessen Fehler- bzw. Hinweistext (Screenreader)
const FieldContext = createContext<{ describedBy?: string; invalid: boolean }>({ invalid: false });

function useFieldAria(props: Pick<AriaAttributes, "aria-describedby" | "aria-invalid">) {
  const field = useContext(FieldContext);
  return {
    "aria-describedby": props["aria-describedby"] ?? field.describedBy,
    "aria-invalid": props["aria-invalid"] ?? (field.invalid || undefined),
  };
}

export function Field({
  label,
  error,
  hint,
  className = "",
  children,
}: {
  label: string;
  error?: string;
  hint?: string;
  className?: string;
  children: (id: string) => ReactNode;
}) {
  const id = useId();
  const describedBy = error || hint ? `${id}-text` : undefined;
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label htmlFor={id} className="text-[12.5px] font-semibold text-muted">
        {label}
      </label>
      <FieldContext.Provider value={{ describedBy, invalid: !!error }}>{children(id)}</FieldContext.Provider>
      {error ? (
        <span id={describedBy} className="text-[12px] text-warn-text">
          {error}
        </span>
      ) : (
        hint && (
          <span id={describedBy} className="text-[12px] text-faint">
            {hint}
          </span>
        )
      )}
    </div>
  );
}

export function Input(props: ComponentProps<"input">) {
  return <input {...props} {...useFieldAria(props)} className={`${control} ${lineHeight} ${props.className ?? ""}`} />;
}

/**
 * Knöpfe oder Kästchen in einer Zeile mit Feldern: steht auf Höhe der Eingaben, auch wenn
 * ein Feld daneben einen Hinweis oder Fehler darunter hat. Zeile mit `items-start` bauen.
 */
export function FieldAction({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <span aria-hidden="true" className="invisible text-[12.5px] font-semibold">
        &nbsp;
      </span>
      <div className={`flex ${lineHeight} items-center gap-3`}>{children}</div>
    </div>
  );
}

export function Select(props: ComponentProps<"select">) {
  return <select {...props} {...useFieldAria(props)} className={`${control} ${lineHeight} ${props.className ?? ""}`} />;
}

export function Textarea(props: ComponentProps<"textarea">) {
  return <textarea {...props} {...useFieldAria(props)} className={`${control} min-h-[80px] ${props.className ?? ""}`} />;
}

export function Checkbox({ label, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2">
      <input type="checkbox" {...props} className="size-4 accent-[var(--color-accent)]" />
      {label}
    </label>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex flex-wrap gap-1 border border-line bg-head p-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`px-3 py-1.5 text-[13px] font-semibold ${
            value === o.value ? "bg-accent/12 text-accent" : "text-muted hover:text-text"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

type ButtonProps = ComponentProps<"button"> & { variant?: "primary" | "secondary" | "ghost" | "danger" };

export function Button({ variant = "secondary", className = "", ...props }: ButtonProps) {
  const styles = {
    primary: "border-0 bg-accent text-accent-ink hover:brightness-110",
    secondary: "border border-info-line bg-info-bg text-blue hover:bg-info-hover",
    ghost: "border border-line bg-transparent text-muted hover:text-text",
    danger: "border border-warn bg-warn-bg text-warn-text hover:brightness-110",
  }[variant];
  return (
    <button
      type="button"
      {...props}
      className={`inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-[13px] font-semibold disabled:opacity-50 ${styles} ${className}`}
    />
  );
}

export function ErrorBox({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
      {message}
    </div>
  );
}

/** Leere Eingaben als null an die API senden. */
export function orNull(v: string): string | null {
  const t = v.trim();
  return t ? t : null;
}
