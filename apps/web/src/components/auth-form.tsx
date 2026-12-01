"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, authenticate } from "@/lib/api";
import { BusyLabel, ErrorNotice, Logo } from "@/components/ui/primitives";

function friendlyAuthError(reason: unknown, registration: boolean): string {
  if (reason instanceof ApiError) {
    if (reason.status === 401) return "That email and password don’t match. Check them and try again.";
    if (reason.status === 409) return "An account with this email already exists. Log in instead.";
    if (reason.status === 429) return "Too many attempts. Wait a minute, then try again.";
    if (reason.status >= 500) return "TellSmith couldn’t finish that just now. Try again in a moment.";
    return reason.message || (registration ? "Check the details and try again." : "Check your email and password.");
  }
  return "Can’t reach TellSmith right now. Check your connection and try again.";
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const registration = mode === "register";

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    setPending(true); setError(null);
    try {
      await authenticate(registration ? "/auth/register" : "/auth/login", email, password);
      router.replace("/workspace");
    } catch (reason) {
      setError(friendlyAuthError(reason, registration));
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="auth">
      <header style={{ display: "flex", alignItems: "center", padding: "20px 24px" }}>
        <Logo />
        {registration && (
          <span style={{ marginLeft: "auto", fontSize: 14, color: "var(--gray-700)" }}>
            Have an account? <Link href="/login" style={{ fontWeight: 500, textDecoration: "none" }}>Log in</Link>
          </span>
        )}
      </header>
      <main style={{ flex: "1 1 auto", display: "flex", alignItems: "center", justifyContent: "center", padding: "24px 16px 96px" }}>
        <div style={{ width: "100%", maxWidth: registration ? 420 : 400, display: "flex", flexDirection: "column", gap: 24 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, textAlign: "center" }}>
            <h1 className="t-h2">{registration ? "Create your account" : "Log in to TellSmith"}</h1>
            <p className="muted">{registration ? "You’ll set up your first client workspace next." : "Pick up where your last call left off."}</p>
          </div>

          <form className="auth-card" onSubmit={submit} noValidate={false}>
            {error && <ErrorNotice>{error}</ErrorNotice>}
            <div className="field">
              <label className="field-label" htmlFor="email">Work email</label>
              <input className="input" id="email" type="email" required autoComplete="email" placeholder="you@company.com"
                value={email} onChange={event => setEmail(event.target.value)} />
            </div>
            <div className="field">
              <label className="field-label" htmlFor="password">Password</label>
              <input className="input" id="password" type="password" required minLength={registration ? 12 : 1}
                autoComplete={registration ? "new-password" : "current-password"}
                aria-describedby={registration ? "password-hint" : undefined}
                value={password} onChange={event => setPassword(event.target.value)} />
              {registration && <span className="field-hint" id="password-hint">At least 12 characters.</span>}
            </div>
            <button type="submit" className="btn btn-primary btn-lg" aria-busy={pending} style={{ marginTop: 4 }}>
              <BusyLabel busy={pending} idle={registration ? "Create account" : "Log in"} working={registration ? "Creating account…" : "Logging in…"} />
            </button>
          </form>

          <div style={{ display: "flex", flexDirection: "column", gap: 8, textAlign: "center", fontSize: 14, color: "var(--gray-700)" }}>
            {!registration && <span>New to TellSmith? <Link href="/register" style={{ fontWeight: 500, textDecoration: "none" }}>Create an account</Link></span>}
            <span style={{ fontSize: 13 }}>Just looking? <Link href="/demo" style={{ textDecoration: "none" }}>See a demo call</Link></span>
          </div>
        </div>
      </main>
    </div>
  );
}
