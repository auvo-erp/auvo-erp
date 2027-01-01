import type { PermissionInfo } from "../../api/access";

const prefixOf = (key: string) => key.split(".")[0];

/** Rechte einer Rolle, gruppiert wie im Katalog. Muster („alles in diesem Bereich“,
 *  „alle Leserechte“) schließen auch Rechte künftiger Module ein. */
export function PermissionMatrix({
  catalog,
  value,
  onChange,
  disabled,
}: {
  catalog: PermissionInfo[];
  value: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}) {
  const set = new Set(value);
  const all = set.has("*");
  const allRead = all || set.has("*.read");
  const toggle = (grant: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(grant);
    else next.delete(grant);
    onChange([...next].toSorted());
  };

  const groups = new Map<string, PermissionInfo[]>();
  for (const p of catalog) groups.set(p.group, [...(groups.get(p.group) ?? []), p]);

  return (
    <div className="flex flex-col gap-4">
      {all && (
        <p className="m-0 border border-accent bg-head px-3.5 py-2.5">
          Diese Rolle hat <strong>alle Rechte</strong>, auch die künftiger Module.
        </p>
      )}
      <Check
        label="Alle Leserechte"
        hint="Ansehen in allen Bereichen, auch in künftig installierten Modulen"
        checked={allRead}
        disabled={disabled || all}
        onChange={(on) => toggle("*.read", on)}
      />
      {[...groups.entries()].map(([group, perms]) => {
        const prefixes = [...new Set(perms.map((p) => prefixOf(p.key)))];
        return (
          <fieldset key={group} className="m-0 border border-line-soft p-3.5">
            <legend className="px-1 text-[12px] font-semibold uppercase tracking-[0.1em] text-muted">{group}</legend>
            <div className="flex flex-col gap-2">
              {prefixes.map((prefix) => (
                <Check
                  key={prefix}
                  label={prefixes.length > 1 ? `Alles in „${prefix}“` : "Alles in diesem Bereich"}
                  hint="Auch Rechte, die später dazukommen"
                  checked={all || set.has(`${prefix}.*`)}
                  disabled={disabled || all}
                  onChange={(on) => toggle(`${prefix}.*`, on)}
                />
              ))}
              <div className="ml-6 flex flex-col gap-2 border-l border-line-soft pl-3">
                {perms.map((p) => {
                  const implied =
                    all || set.has(`${prefixOf(p.key)}.*`) || (allRead && p.key.endsWith(".read"));
                  return (
                    <Check
                      key={p.key}
                      label={p.label}
                      hint={p.description || p.key}
                      checked={implied || set.has(p.key)}
                      disabled={disabled || implied}
                      onChange={(on) => toggle(p.key, on)}
                    />
                  );
                })}
              </div>
            </div>
          </fieldset>
        );
      })}
    </div>
  );
}

function Check({
  label,
  hint,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <label className={`flex items-start gap-2.5 ${disabled ? "opacity-70" : "cursor-pointer"}`}>
      <input
        type="checkbox"
        className="mt-0.5 size-4 accent-[var(--color-accent)]"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-[12px] text-muted">{hint}</span>}
      </span>
    </label>
  );
}
