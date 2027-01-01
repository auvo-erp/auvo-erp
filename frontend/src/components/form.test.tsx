import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Field, Input, Select, Textarea } from "./form";

describe("Field", () => {
  it("verbindet Beschriftung, Fehler und Eingabe", () => {
    render(<Field label="Firmenname" error="Firmenname fehlt">{(id) => <Input id={id} />}</Field>);
    const input = screen.getByLabelText("Firmenname");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Firmenname fehlt");
  });

  it("beschreibt mit dem Hinweis, solange kein Fehler da ist", () => {
    render(<Field label="USt-IdNr." hint="z. B. DE123456789">{(id) => <Select id={id} />}</Field>);
    const select = screen.getByLabelText("USt-IdNr.");
    expect(select).not.toHaveAttribute("aria-invalid");
    expect(select).toHaveAccessibleDescription("z. B. DE123456789");
  });

  it("ohne Fehler und Hinweis keine Beschreibung", () => {
    render(<Field label="Notiz">{(id) => <Textarea id={id} />}</Field>);
    const area = screen.getByLabelText("Notiz");
    expect(area).not.toHaveAttribute("aria-describedby");
    expect(area).not.toHaveAttribute("aria-invalid");
  });

  it("ausdrückliche Angaben gehen vor", () => {
    render(
      <Field label="Code" error="falsch">
        {(id) => <Input id={id} aria-describedby="eigen" aria-invalid={false} />}
      </Field>,
    );
    const input = screen.getByLabelText("Code");
    expect(input).toHaveAttribute("aria-describedby", "eigen");
    expect(input).toHaveAttribute("aria-invalid", "false");
  });

  it("Eingaben außerhalb eines Field bleiben unberührt", () => {
    render(<Input aria-label="Suche" />);
    expect(screen.getByLabelText("Suche")).not.toHaveAttribute("aria-invalid");
  });
});
