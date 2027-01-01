import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import { usePasswordForgot } from "../../api/mail";
import { Button, ErrorBox, Field, Input } from "../../components/form";
import { AuthShell } from "./AuthShell";

export function PasswordForgot() {
  const forgot = usePasswordForgot();
  const [email, setEmail] = useState("");

  function submit(e: FormEvent) {
    e.preventDefault();
    forgot.mutate(email.trim());
  }

  return (
    <AuthShell title="Passwort vergessen" sub="Du bekommst einen Link, mit dem du ein neues Passwort festlegst.">
      {forgot.isSuccess ? (
        <div className="flex flex-col gap-4">
          <p role="status" className="m-0 text-good-text">
            {forgot.data.detail}
          </p>
          <Link to="/anmelden" className="text-blue">
            Zurück zur Anmeldung
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <ErrorBox message={forgot.error?.message} />
          <Field label="E-Mail">
            {(id) => (
              <Input
                id={id}
                type="email"
                autoComplete="username"
                autoFocus
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            )}
          </Field>
          <Button variant="primary" type="submit" disabled={forgot.isPending || !email.trim()}>
            {forgot.isPending ? "Sendet …" : "Link anfordern"}
          </Button>
          <Link to="/anmelden" className="text-[12.5px] text-blue">
            Zurück zur Anmeldung
          </Link>
        </form>
      )}
    </AuthShell>
  );
}
