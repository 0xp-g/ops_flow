import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { api, Deployment, Incident, IncidentDetail, LEVEL, Me, Service, subscribe, Team, token, User } from "./api";
import "./styles.css";

const MeCtx = createContext<Me | null>(null);
const useMe = () => useContext(MeCtx)!;

// Fetch + refetch on every org event (realtime without trusting the event payload).
// Own actions announce a local "changed" event; other users' actions arrive over the WebSocket.
const changed = () => window.dispatchEvent(new Event("of:changed"));

function useLive<T>(path: string, initial: T): [T, () => void] {
  const [data, setData] = useState<T>(initial);
  const load = useCallback(() => { api<T>(path).then(setData).catch(() => {}); }, [path]);
  useEffect(() => {
    load();
    window.addEventListener("of:changed", load);
    const stop = subscribe(load);
    return () => { stop(); window.removeEventListener("of:changed", load); };
  }, [load]);
  return [data, load];
}

function useForm<T extends Record<string, string>>(init: T) {
  const [f, setF] = useState(init);
  return { f, set: (k: keyof T) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value }), reset: () => setF(init) };
}

function ErrorText({ e }: { e: string }) { return e ? <p className="error">{e}</p> : null; }

function Auth({ onAuth }: { onAuth: () => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const { f, set } = useForm({ org_name: "", email: "", password: "" });
  const [err, setErr] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const body = mode === "login" ? { email: f.email, password: f.password } : f;
      const r = await api<{ access_token: string }>(`/api/auth/${mode}`, "POST", body);
      token.set(r.access_token);
      onAuth();
    } catch (x) { setErr((x as Error).message); }
  }
  return (
    <main className="narrow">
      <h1>OpsFlow</h1>
      <form className="card stack" onSubmit={submit}>
        {mode === "signup" && <input placeholder="Organization name" value={f.org_name} onChange={set("org_name")} required />}
        <input type="email" placeholder="Email" value={f.email} onChange={set("email")} required />
        <input type="password" placeholder="Password (8+ chars)" value={f.password} onChange={set("password")} required />
        <button>{mode === "login" ? "Sign in" : "Create organization"}</button>
        <ErrorText e={err} />
        <a href="#" onClick={() => setMode(mode === "login" ? "signup" : "login")}>{mode === "login" ? "New here? Create an organization" : "Have an account? Sign in"}</a>
      </form>
    </main>
  );
}

function Dashboard() {
  const [d] = useLive<{ services: number; deployments: number; incidents_by_status: Record<string, number>; open_incidents_by_severity: Record<string, number> } | null>("/api/dashboard", null);
  if (!d) return null;
  const open = Object.values(d.open_incidents_by_severity).reduce((a, b) => a + b, 0);
  return (
    <div className="grid">
      <div className="card stat"><span>{open}</span>open incidents</div>
      {["sev1", "sev2", "sev3", "sev4"].map((s) => <div key={s} className={`card stat ${s}`}><span>{d.open_incidents_by_severity[s] ?? 0}</span>{s} open</div>)}
      <div className="card stat"><span>{d.services}</span>services</div>
      <div className="card stat"><span>{d.deployments}</span>deployments</div>
    </div>
  );
}

function Incidents() {
  const [list] = useLive<Incident[]>("/api/incidents", []);
  const [services] = useLive<Service[]>("/api/services", []);
  const { f, set, reset } = useForm({ title: "", service_id: "", severity: "sev3" });
  const [err, setErr] = useState("");
  const name = (id: number) => services.find((s) => s.id === id)?.name ?? id;
  async function create(e: React.FormEvent) {
    e.preventDefault();
    try { await api("/api/incidents", "POST", { ...f, service_id: Number(f.service_id) }); reset(); setErr(""); changed(); } catch (x) { setErr((x as Error).message); }
  }
  return (
    <>
      <form className="card row" onSubmit={create}>
        <input className="grow" placeholder="What is broken?" value={f.title} onChange={set("title")} required />
        <select value={f.service_id} onChange={set("service_id")} required><option value="">service…</option>{services.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select value={f.severity} onChange={set("severity")}>{["sev1", "sev2", "sev3", "sev4"].map((s) => <option key={s}>{s}</option>)}</select>
        <button>Declare incident</button>
      </form>
      <ErrorText e={err} />
      <table className="card"><tbody>
        {list.map((i) => (
          <tr key={i.id}><td><span className={`pill ${i.severity}`}>{i.severity}</span></td><td><Link to={`/incidents/${i.id}`}>#{i.id} {i.title}</Link></td>
            <td>{name(i.service_id)}</td><td><span className={`pill st-${i.status}`}>{i.status}</span></td><td className="muted">{new Date(i.created_at).toLocaleString()}</td></tr>
        ))}
      </tbody></table>
    </>
  );
}

function IncidentPage() {
  const { id } = useParams();
  const me = useMe();
  const [inc, reload] = useLive<IncidentDetail | null>(`/api/incidents/${id}`, null);
  const [comment, setComment] = useState("");
  const pm = useForm({ summary: "", root_cause: "", impact: "", action_items: "" });
  const [err, setErr] = useState("");
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); setErr(""); changed(); reload(); } catch (x) { setErr((x as Error).message); } };
  if (!inc) return null;
  return (
    <div className="cols">
      <section>
        <div className="card">
          <h2><span className={`pill ${inc.severity}`}>{inc.severity}</span> #{inc.id} {inc.title}</h2>
          <div className="row">Status:
            {["open", "investigating", "identified", "monitoring", "resolved"].map((s) => (
              <button key={s} className={s === inc.status ? "" : "ghost"} onClick={() => act(() => api(`/api/incidents/${inc.id}`, "PATCH", { status: s }))}>{s}</button>
            ))}
          </div>
          <ErrorText e={err} />
        </div>
        <form className="card row" onSubmit={(e) => { e.preventDefault(); act(() => api(`/api/incidents/${inc.id}/comments`, "POST", { body: comment })).then(() => setComment("")); }}>
          <input className="grow" placeholder="Add an update to the timeline" value={comment} onChange={(e) => setComment(e.target.value)} required /><button>Post</button>
        </form>
        <ol className="card timeline">
          {inc.timeline.map((e) => (
            <li key={e.id}><b>{e.kind.replace("_", " ")}</b>{e.from_status && <> {e.from_status} → {e.to_status}</>} <span className="muted">{new Date(e.created_at).toLocaleTimeString()} · user {e.actor_id}</span>{e.body && <p>{e.body}</p>}</li>
          ))}
        </ol>
      </section>
      <aside className="card">
        <h3>Postmortem</h3>
        {inc.postmortem && <dl><dt>Summary</dt><dd>{inc.postmortem.summary}</dd><dt>Root cause</dt><dd>{inc.postmortem.root_cause}</dd><dt>Impact</dt><dd>{inc.postmortem.impact}</dd><dt>Action items</dt><dd>{inc.postmortem.action_items}</dd></dl>}
        {inc.status !== "resolved" ? <p className="muted">Available once the incident is resolved.</p> : me.role_level >= LEVEL.manager ? (
          <form className="stack" onSubmit={(e) => { e.preventDefault(); act(() => api(`/api/incidents/${inc.id}/postmortem`, "PUT", pm.f)); }}>
            {(["summary", "root_cause", "impact", "action_items"] as const).map((k) => <textarea key={k} placeholder={k.replace("_", " ")} value={pm.f[k]} onChange={pm.set(k)} required={k === "summary" || k === "root_cause"} />)}
            <button>{inc.postmortem ? "Update" : "Publish"} postmortem</button>
          </form>
        ) : <p className="muted">Managers write postmortems.</p>}
      </aside>
    </div>
  );
}

function Services() {
  const me = useMe();
  const [services] = useLive<Service[]>("/api/services", []);
  const [teams] = useLive<Team[]>("/api/teams", []);
  const [users] = useLive<User[]>("/api/users", []);
  const svc = useForm({ name: "", team_id: "" });
  const team = useForm({ name: "" });
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<unknown>) => { try { await fn(); setErr(""); changed(); } catch (x) { setErr((x as Error).message); } };
  const mgr = me.role_level >= LEVEL.manager;
  return (
    <div className="cols">
      <section className="card">
        <h3>Services</h3>
        {mgr && <form className="row" onSubmit={(e) => { e.preventDefault(); run(() => api("/api/services", "POST", { name: svc.f.name, team_id: svc.f.team_id ? Number(svc.f.team_id) : null })).then(svc.reset); }}>
          <input placeholder="service name" value={svc.f.name} onChange={svc.set("name")} required />
          <select value={svc.f.team_id} onChange={svc.set("team_id")}><option value="">owning team…</option>{teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select><button>Add</button>
        </form>}
        <ul>{services.map((s) => <li key={s.id}>{s.name} <span className="muted">{teams.find((t) => t.id === s.team_id)?.name ?? ""}</span></li>)}</ul>
      </section>
      <section className="card">
        <h3>Teams</h3>
        {mgr && <form className="row" onSubmit={(e) => { e.preventDefault(); run(() => api("/api/teams", "POST", team.f)).then(team.reset); }}><input placeholder="team name" value={team.f.name} onChange={team.set("name")} required /><button>Add</button></form>}
        {teams.map((t) => (
          <div key={t.id}><b>{t.name}</b>: {t.members.map((m) => m.name).join(", ") || <span className="muted">no members</span>}
            {mgr && <select value="" onChange={(e) => run(() => api(`/api/teams/${t.id}/members`, "POST", { user_id: Number(e.target.value) }))}><option value="">+ member</option>{users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select>}
          </div>
        ))}
        <ErrorText e={err} />
      </section>
    </div>
  );
}

function Deployments() {
  const me = useMe();
  const [list] = useLive<Deployment[]>("/api/deployments", []);
  const [services] = useLive<Service[]>("/api/services", []);
  const { f, set, reset } = useForm({ service_id: "", version: "", environment: "production", status: "succeeded" });
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<unknown>) => { try { await fn(); setErr(""); changed(); } catch (x) { setErr((x as Error).message); } };
  const name = (id: number) => services.find((s) => s.id === id)?.name ?? id;
  const mgr = me.role_level >= LEVEL.manager;
  return (
    <>
      {mgr && <form className="card row" onSubmit={(e) => { e.preventDefault(); run(() => api("/api/deployments", "POST", { ...f, service_id: Number(f.service_id) })).then(reset); }}>
        <select value={f.service_id} onChange={set("service_id")} required><option value="">service…</option>{services.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <input placeholder="version" value={f.version} onChange={set("version")} required />
        <select value={f.environment} onChange={set("environment")}>{["production", "staging", "dev"].map((x) => <option key={x}>{x}</option>)}</select>
        <select value={f.status} onChange={set("status")}><option>succeeded</option><option>failed</option></select>
        <button>Record release</button>
      </form>}
      <ErrorText e={err} />
      <table className="card"><tbody>
        {list.map((d) => (
          <tr key={d.id}><td>#{d.id}</td><td>{name(d.service_id)}</td><td className="mono">{d.version}</td><td>{d.environment}</td><td><span className={`pill st-${d.status}`}>{d.status}</span></td>
            <td className="muted">{d.rollback_of_id ? `rollback of #${d.rollback_of_id}` : d.notes}</td>
            <td>{mgr && d.status === "succeeded" && <button className="ghost" onClick={() => run(() => api(`/api/deployments/${d.id}/rollback`, "POST"))}>Roll back</button>}</td></tr>
        ))}
      </tbody></table>
    </>
  );
}

function People() {
  const [users] = useLive<User[]>("/api/users", []);
  const { f, set, reset } = useForm({ email: "", name: "", password: "", role: "member" });
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<unknown>) => { try { await fn(); setErr(""); changed(); } catch (x) { setErr((x as Error).message); } };
  return (
    <>
      <form className="card row" onSubmit={(e) => { e.preventDefault(); run(() => api("/api/users", "POST", f)).then(reset); }}>
        <input placeholder="name" value={f.name} onChange={set("name")} required /><input type="email" placeholder="email" value={f.email} onChange={set("email")} required />
        <input type="password" placeholder="temp password" value={f.password} onChange={set("password")} required />
        <select value={f.role} onChange={set("role")}><option>member</option><option>manager</option><option>admin</option></select><button>Invite</button>
      </form>
      <ErrorText e={err} />
      <table className="card"><tbody>{users.map((u) => (
        <tr key={u.id}><td>{u.name}</td><td>{u.email}</td>
          <td><select value={u.role} onChange={(e) => run(() => api(`/api/users/${u.id}`, "PATCH", { role: e.target.value }))}><option>member</option><option>manager</option><option>admin</option>{!["member", "manager", "admin"].includes(u.role) && <option>{u.role}</option>}</select></td>
          <td><button className="ghost" onClick={() => run(() => api(`/api/users/${u.id}`, "PATCH", { is_active: !u.is_active }))}>{u.is_active ? "Deactivate" : "Activate"}</button></td></tr>
      ))}</tbody></table>
    </>
  );
}

function Shell({ me, onLogout }: { me: Me; onLogout: () => void }) {
  return (
    <MeCtx.Provider value={me}>
      <main>
        <header className="row">
          <h1 className="grow">OpsFlow</h1>
          <nav><NavLink to="/" end>Dashboard</NavLink><NavLink to="/incidents">Incidents</NavLink><NavLink to="/services">Services</NavLink><NavLink to="/deployments">Releases</NavLink>{me.role_level >= LEVEL.admin && <NavLink to="/people">People</NavLink>}</nav>
          <span className="muted">{me.email} ({me.role})</span><button className="ghost" onClick={onLogout}>Sign out</button>
        </header>
        <Routes>
          <Route path="/" element={<Dashboard />} /><Route path="/incidents" element={<Incidents />} /><Route path="/incidents/:id" element={<IncidentPage />} />
          <Route path="/services" element={<Services />} /><Route path="/deployments" element={<Deployments />} />
          <Route path="/people" element={me.role_level >= LEVEL.admin ? <People /> : <Navigate to="/" />} />
        </Routes>
      </main>
    </MeCtx.Provider>
  );
}

function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const navigate = useNavigate();
  const load = useCallback(() => { if (!token.get()) return setMe(null); api<Me>("/api/me").then(setMe).catch(() => setMe(null)); }, []);
  useEffect(load, [load]);
  if (me === undefined) return null;
  if (me === null) return <Auth onAuth={load} />;
  return <Shell me={me} onLogout={() => { token.clear(); setMe(null); navigate("/"); }} />;
}

createRoot(document.getElementById("root")!).render(<BrowserRouter><App /></BrowserRouter>);
