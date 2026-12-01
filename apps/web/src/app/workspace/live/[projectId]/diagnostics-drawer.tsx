"use client";

import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { bindEngineer, extractScope, transcriptLines } from "@/lib/api";

function SessionSetupPanel() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [participantId, setParticipantId] = useState("");
  const [lineCount, setLineCount] = useState(0);
  const [bound, setBound] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { const timer = window.setTimeout(() => setSessionId(new URLSearchParams(window.location.search).get("session")), 0); return () => window.clearTimeout(timer); }, []);
  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    const refresh = () => { void transcriptLines(sessionId).then(lines => { if (active) setLineCount(lines.length); }).catch(() => undefined); };
    refresh();
    const timer = window.setInterval(refresh, 2500);
    return () => { active = false; window.clearInterval(timer); };
  }, [sessionId]);
  async function bind() { if (!sessionId || !participantId.trim()) return; setBusy(true); setMessage(""); try { await bindEngineer(sessionId, participantId.trim()); setBound(true); setMessage("Engineer bound for this meeting."); } catch (reason) { setMessage(reason instanceof Error ? reason.message : "Could not bind the engineer."); } finally { setBusy(false); } }
  async function extract() { if (!sessionId || !lineCount) return; setBusy(true); setMessage(""); try { await extractScope(sessionId); setMessage("Scope extraction requested."); } catch (reason) { setMessage(reason instanceof Error ? reason.message : "Could not extract scope."); } finally { setBusy(false); } }
  return <section className="diagnostic-panel stack"><h2>Session setup</h2><p className="muted">Bind the authenticated engineer before locking scope.</p>{bound ? <p role="status">{message || "Engineer bound for this meeting."}</p> : <><label>Meeting participant ID<input aria-label="External engineer participant ID" value={participantId} onChange={event => setParticipantId(event.target.value)} placeholder="Participant ID" /></label><button className="secondary" disabled={busy || !participantId.trim()} onClick={() => void bind()}>Bind engineer</button></>}<button className="secondary" disabled={busy || !lineCount} onClick={() => void extract()}>Extract scope from transcript</button>{message && !bound && <p role="alert" className="error">{message}</p>}</section>;
}

export function DiagnosticsDrawer({ children }: { children: ReactNode }) {
  return <details className="diagnostics-drawer"><summary>Diagnostics and supporting tools</summary><div className="diagnostics-content"><SessionSetupPanel />{children}</div></details>;
}
