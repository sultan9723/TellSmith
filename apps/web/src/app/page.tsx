import Link from "next/link";
import { Logo } from "@/components/ui/primitives";
import { IconPlay } from "@/components/ui/icons";
import { WorkspaceShot } from "@/components/workspace/workspace-shot";

export default function Home() {
  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <header className="page-narrow" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 12, paddingTop: 20, paddingBottom: 20 }}>
        <Logo />
        <nav aria-label="Account" style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 4 }}>
          <Link className="btn btn-ghost" href="/login">Log in</Link>
          <Link className="btn btn-secondary" href="/register">Create account</Link>
        </nav>
      </header>

      <main style={{ flex: "1 1 auto" }}>
        <section className="page-narrow" style={{ padding: "88px 24px 56px", display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center", gap: 32 }}>
          <h1 className="t-display" style={{ maxWidth: 920, fontSize: 52, lineHeight: "60px", letterSpacing: "-0.025em" }}>
            TellSmith turns a live client call into requirements, each quoted in the client’s own words and approved before you hang up.
          </h1>
          <p className="muted" style={{ maxWidth: 640, margin: 0, fontSize: 18, lineHeight: "28px" }}>
            Afterwards, the approved requirements are built into an n8n workflow and run against test cases.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: 12 }}>
            <Link className="btn btn-primary btn-lg" href="/demo"><IconPlay size={16} />See a demo call</Link>
            <Link className="btn btn-secondary btn-lg" href="/register">Create an account</Link>
          </div>
          <p className="t-small muted">The demo is a recorded sample call. No sign-up needed.</p>
        </section>

        <section aria-label="Product screenshot" style={{ maxWidth: 1248, margin: "0 auto", padding: "0 24px 24px" }}>
          <figure style={{ margin: 0, display: "flex", flexDirection: "column", gap: 16 }}>
            <WorkspaceShot />
            <figcaption className="t-small muted" style={{ textAlign: "center" }}>The workspace mid-call. Clicking a quote jumps to the exact line it came from.</figcaption>
          </figure>
        </section>
      </main>

      <footer className="page-narrow" style={{ marginTop: 56, paddingTop: 24, paddingBottom: 24, borderTop: "1px solid var(--gray-200)", display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", fontSize: 13, color: "var(--gray-700)" }}>
        <span>TellSmith</span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 20 }}>
          <Link href="/login" style={{ color: "var(--gray-700)" }}>Log in</Link>
          <Link href="/register" style={{ color: "var(--gray-700)" }}>Create account</Link>
        </span>
      </footer>
    </div>
  );
}
