"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, Organization, Project, User, createOrganization, createProject, currentUser, logout, organizations, projects, refreshCsrf, updateProject } from "@/lib/api";
import { BusyLabel, EmptyState, ErrorNotice, Logo } from "@/components/ui/primitives";
import { IconChevronRight, IconMic, IconPlus, IconSpinner } from "@/components/ui/icons";

const slugify = (value: string) => value.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "") || "workspace";

function friendly(reason: unknown, fallback: string): string {
  if (reason instanceof ApiError) {
    if (reason.status === 409) return "That name is already in use. Try a different one.";
    if (reason.status === 403) return "You don’t have permission to do that in this workspace.";
    if (reason.status >= 500) return "TellSmith couldn’t finish that just now. Try again in a moment.";
    return reason.message || fallback;
  }
  return "Can’t reach TellSmith right now. Check your connection and try again.";
}

const initials = (name: string) => name.trim().charAt(0).toUpperCase() || "?";
const shortDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });

export default function WorkspacePage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [active, setActive] = useState<Organization | null>(null);
  const [items, setItems] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [projectsLoading, setProjectsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The initial load failed: we do not know whether clients exist, so no empty state may claim there are none.
  const [loadFailed, setLoadFailed] = useState(false);
  const [addingOrg, setAddingOrg] = useState(false);
  const [addingProject, setAddingProject] = useState(false);
  const [editing, setEditing] = useState<Project | null>(null);
  const [saving, setSaving] = useState(false);

  const loadProjects = async (org: Organization) => {
    setActive(org); setEditing(null); setAddingProject(false); setProjectsLoading(true);
    try { setItems(await projects(org.id)); }
    catch (reason) { setError(friendly(reason, "Could not load this client’s calls.")); }
    finally { setProjectsLoading(false); }
  };

  const loadWorkspace = async () => {
    setError(null); setLoadFailed(false);
    try {
      setUser(await currentUser());
      await refreshCsrf();
      const result = await organizations();
      setOrgs(result);
      if (result[0]) await loadProjects(result[0]);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) { router.replace("/login"); return; }
      setLoadFailed(true);
      setError(reason instanceof ApiError
        ? `Couldn’t load your clients. The TellSmith server answered with an error (HTTP ${reason.status}).`
        : "Couldn’t reach the TellSmith server, so your clients could not be loaded.");
    } finally { setLoading(false); }
  };

  useEffect(() => {
    void loadWorkspace();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run once on mount; router is stable
  }, [router]);

  const newOrg = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(new FormData(form).get("name")).trim();
    if (!name) return;
    setSaving(true); setError(null);
    try {
      const org = await createOrganization(name, slugify(name));
      setOrgs(old => [org, ...old]); setAddingOrg(false); form.reset();
      await loadProjects(org);
    } catch (reason) { setError(friendly(reason, "Could not add this client.")); }
    finally { setSaving(false); }
  };

  const newProject = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!active) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const name = String(data.get("name")).trim();
    if (!name) return;
    setSaving(true); setError(null);
    try {
      const project = await createProject(active.id, name, slugify(name), String(data.get("description") ?? "").trim());
      setItems(old => [project, ...old]); setAddingProject(false); form.reset();
    } catch (reason) { setError(friendly(reason, "Could not create this project.")); }
    finally { setSaving(false); }
  };

  const saveProject = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!active || !editing) return;
    const data = new FormData(event.currentTarget);
    setSaving(true); setError(null);
    try {
      const saved = await updateProject(active.id, editing.id, { name: String(data.get("name")).trim(), description: String(data.get("description") ?? "").trim() || null });
      setItems(old => old.map(item => item.id === saved.id ? saved : item)); setEditing(null);
    } catch (reason) { setError(friendly(reason, "Could not save changes.")); }
    finally { setSaving(false); }
  };

  const signOut = async () => {
    try { await logout(); } finally { router.replace("/login"); }
  };

  if (loading) {
    return (
      <main style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
        <p role="status" className="muted" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><IconSpinner size={16} />Loading your workspaces…</p>
      </main>
    );
  }

  const label = user?.email ?? "Account";

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <header style={{ display: "flex", alignItems: "center", gap: 12, minHeight: 56, padding: "0 24px", borderBottom: "1px solid var(--gray-200)" }}>
        <Logo href="/workspace" />
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 8 }}>
          <span className="avatar avatar-you" style={{ width: 26, height: 26, fontSize: 11 }} aria-hidden>{initials(label)}</span>
          <span className="t-small" style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => void signOut()}>Sign out</button>
        </div>
      </header>

      <div className="page-narrow" style={{ flex: "1 1 auto", display: "flex", flexWrap: "wrap", gap: 40, paddingTop: 40, paddingBottom: 64 }}>
        <nav aria-label="Clients" style={{ flex: "1 1 220px", maxWidth: 280, display: "flex", flexDirection: "column", gap: 12 }}>
          <span className="eyebrow" style={{ padding: "0 10px" }}>Clients</span>
          {orgs.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              {orgs.map(org => (
                <button key={org.id} type="button" className="org-btn" aria-current={active?.id === org.id} onClick={() => void loadProjects(org)}>
                  <span className="org-mark">{initials(org.name)}</span>
                  <span style={{ flex: "1 1 auto", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{org.name}</span>
                </button>
              ))}
            </div>
          )}
          {loadFailed && <p className="t-small muted" style={{ padding: "0 10px" }}>Clients could not be loaded.</p>}
          {!loadFailed && orgs.length === 0 && !addingOrg && <p className="t-small muted" style={{ padding: "0 10px" }}>No clients yet. Add the first company you’re working with.</p>}
          {loadFailed ? null : addingOrg ? (
            <form onSubmit={newOrg} className="stack" style={{ padding: "0 4px" }}>
              <div className="field">
                <label className="field-label" htmlFor="org-name">Client name</label>
                <input className="input" id="org-name" name="name" required autoFocus placeholder="Northwind Supply" />
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="submit" className="btn btn-primary btn-sm" aria-busy={saving}><BusyLabel busy={saving} idle="Add client" working="Adding…" /></button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAddingOrg(false)}>Cancel</button>
              </div>
            </form>
          ) : (
            <button type="button" className="org-btn" style={{ color: "var(--gray-700)" }} onClick={() => setAddingOrg(true)}>
              <span className="org-mark" style={{ background: "transparent", border: "1px dashed var(--gray-400)", color: "var(--gray-700)" }}><IconPlus size={12} /></span>
              Add a client
            </button>
          )}
        </nav>

        <main style={{ flex: "999 1 560px", minWidth: 0, display: "flex", flexDirection: "column", gap: 24 }}>
          {error && <ErrorNotice>{error}</ErrorNotice>}
          {loadFailed && (
            <div>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setLoading(true); void loadWorkspace(); }}>Try again</button>
            </div>
          )}

          {loadFailed ? null : !active ? (
            <EmptyState icon={<IconPlus size={18} />} title="Add your first client"
              action={<button type="button" className="btn btn-primary" style={{ marginTop: 6 }} onClick={() => setAddingOrg(true)}>Add a client</button>}>
              Each client gets its own space for calls, requirements and approvals.
            </EmptyState>
          ) : (
            <>
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "flex-end", gap: 16 }}>
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <h1 className="t-h2">{active.name}</h1>
                  <p className="muted">{projectsLoading ? "Loading projects…" : items.length === 0 ? "No projects yet" : `${items.length} project${items.length === 1 ? "" : "s"}`}</p>
                </div>
                {!addingProject && (
                  <button type="button" className="btn btn-primary" style={{ marginLeft: "auto" }} onClick={() => { setAddingProject(true); setEditing(null); }}>
                    <IconPlus size={16} />New project
                  </button>
                )}
              </div>

              {addingProject && (
                <form onSubmit={newProject} className="panel" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 16 }}>
                  <h2 className="t-title">New project</h2>
                  <div className="field">
                    <label className="field-label" htmlFor="project-name">Project name</label>
                    <input className="input" id="project-name" name="name" required autoFocus placeholder="Refund approvals" />
                  </div>
                  <div className="field">
                    <label className="field-label" htmlFor="project-description">What it’s about <span className="muted" style={{ fontWeight: 400 }}>(optional)</span></label>
                    <textarea className="textarea" id="project-description" name="description" placeholder="Hold large refunds for finance review" />
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button type="submit" className="btn btn-primary" aria-busy={saving}><BusyLabel busy={saving} idle="Create project" working="Creating…" /></button>
                    <button type="button" className="btn btn-ghost" onClick={() => setAddingProject(false)}>Cancel</button>
                  </div>
                </form>
              )}

              {!projectsLoading && items.length === 0 && !addingProject && (
                <EmptyState icon={<IconMic size={18} />} title="No projects with this client yet"
                  action={<button type="button" className="btn btn-secondary" style={{ marginTop: 6 }} onClick={() => setAddingProject(true)}>New project</button>}>
                  Create a project, then start a call. TellSmith drafts requirements from what the client says, each with the quote it came from.
                </EmptyState>
              )}

              {items.length > 0 && (
                <div className="panel" style={{ overflow: "hidden" }}>
                  {items.map(project => editing?.id === project.id ? (
                    <form key={project.id} onSubmit={saveProject} className="proj-row" style={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 12, background: "var(--gray-50)" }}>
                      <div className="field">
                        <label className="field-label" htmlFor="edit-name">Project name</label>
                        <input className="input" id="edit-name" name="name" required defaultValue={project.name} />
                      </div>
                      <div className="field">
                        <label className="field-label" htmlFor="edit-description">What it’s about</label>
                        <textarea className="textarea" id="edit-description" name="description" defaultValue={project.description ?? ""} />
                      </div>
                      <div style={{ display: "flex", gap: 8 }}>
                        <button type="submit" className="btn btn-primary btn-sm" aria-busy={saving}><BusyLabel busy={saving} idle="Save changes" working="Saving…" /></button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>Cancel</button>
                      </div>
                    </form>
                  ) : (
                    <div key={project.id} className="proj-row">
                      <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 0 }}>
                        <Link className="proj-link" href={`/workspace/live/${project.id}`}>{project.name}</Link>
                        <span className="t-small muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{project.description || "No description"}</span>
                      </div>
                      <span className="t-small muted tnum">Created {shortDate(project.created_at)}</span>
                      <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setEditing(project); setAddingProject(false); }}>Edit</button>
                        <Link className="btn btn-secondary btn-sm" href={`/workspace/live/${project.id}`}>Open<IconChevronRight /></Link>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
