"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { ApiError, authenticate } from "@/lib/api";
import { useRouter } from "next/navigation";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setPending(true); setError(null);
    try { await authenticate(mode === "login" ? "/auth/login" : "/auth/register", email, password); router.replace("/workspace"); }
    catch (reason) { setError(reason instanceof ApiError ? reason.message : "Unable to connect to TellSmith."); }
    finally { setPending(false); }
  };
  const registration = mode === "register";
  return <main className="auth-shell"><form className="panel stack" onSubmit={submit}>
    <p className="eyebrow">TellSmith</p><h1>{registration ? "Create your workspace account" : "Welcome back"}</h1>
    <p className="muted">{registration ? "Use a password with at least 12 characters." : "Sign in to your engineering workspace."}</p>
    <label>Email<input type="email" required autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
    <label>Password<input type="password" required minLength={registration ? 12 : 1} autoComplete={registration ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
    {error && <p className="error" role="alert">{error}</p>}
    <button disabled={pending}>{pending ? "Working…" : registration ? "Create account" : "Sign in"}</button>
    <p className="muted">{registration ? "Already have an account? " : "Need an account? "}<Link href={registration ? "/login" : "/register"}>{registration ? "Sign in" : "Register"}</Link></p>
  </form></main>;
}
