import { Field, Input, Select } from "@auvo/core";

import type { FintsStep } from "./api";

type Question = Pick<FintsStep, "text" | "options" | "image" | "waiting"> & { ask: string | null };

/** Rückfrage der Bank: Freigabe in der App, TAN, Verfahren oder Gerät (Abruf und Überweisung). */
export function FintsQuestion({
  step,
  answer,
  onAnswer,
  what,
}: {
  step: Question;
  answer: string;
  onAnswer: (value: string) => void;
  /** was freigegeben wird, z. B. „den Abruf“ */
  what: string;
}) {
  return (
    <>
      <div role="status">
        {step.ask === "approve" && (
          <p className="m-0">
            {step.waiting
              ? "Die Bank hat noch keine Freigabe erhalten. Bitte in der Banking-App freigeben und noch einmal weiter."
              : `Bitte ${what} in der Banking-App freigeben, danach hier weiter.`}
          </p>
        )}
        {step.text && <p className="m-0 whitespace-pre-line text-muted">{step.text}</p>}
      </div>
      {step.image && <img src={step.image} alt="Bild für die TAN-App" className="w-48 border border-line bg-white p-2" />}
      {(step.ask === "method" || step.ask === "medium") && (
        <Field label={step.ask === "method" ? "TAN-Verfahren" : "Gerät"}>
          {(id) => (
            <Select id={id} value={answer} onChange={(e) => onAnswer(e.target.value)}>
              {step.options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}
      {step.ask === "tan" && (
        <Field label="TAN">
          {(id) => <Input id={id} value={answer} maxLength={99} autoComplete="one-time-code" onChange={(e) => onAnswer(e.target.value)} />}
        </Field>
      )}
    </>
  );
}
