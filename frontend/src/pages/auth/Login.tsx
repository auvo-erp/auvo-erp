import { type FormEvent, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";

import { useLogin, useMe } from "../../api/auth";
import { DemoLogin } from "../../components/DemoNotice";
import { Button, Checkbox, ErrorBox, Field, Input } from "../../components/form";
import { AuthShell } from "./AuthShell";

export function Login() {
  const me = useMe();
  const login = useLogin();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as { from?: string; notice?: string } | null;
  const from = state?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);

  if (me.data) return <Navigate to={me.data.mfa.state === "pending" ? "/anmelden/code" : from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await login.mutateAsync({ email: email.trim(), password, remember });
      navigate(r.status === "mfa_required" ? "/anmelden/code" : from, { replace: true });
    } catch {
      setPassword("");
    }
  }

  return (
    <AuthShell title="Anmelden">
      <DemoLogin
        onUse={(e, p) => {
          setEmail(e);
          setPassword(p);
        }}
      />
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <ErrorBox message={login.error?.message ?? state?.notice} />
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
        <Field label="Passwort">
          {(id) => (
            <Input
              id={id}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Checkbox label="Angemeldet bleiben (14 Tage)" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
        <Button variant="primary" type="submit" disabled={login.isPending || !email || !password}>
          {login.isPending ? "Prüft …" : "Anmelden"}
        </Button>
        <Link to="/passwort-vergessen" className="text-[12.5px] text-blue">
          Passwort vergessen?
        </Link>
      </form>
    </AuthShell>
  );
}
