export type Me = { id: number; email: string; name: string; org_id: number; role: string; role_level: number };
export type Service = { id: number; name: string; description: string; team_id: number | null };
export type Incident = { id: number; service_id: number; owner_id: number | null; title: string; severity: string; status: string; created_at: string; resolved_at: string | null };
export type TimelineEvent = { id: number; kind: string; body: string; actor_id: number | null; from_status: string | null; to_status: string | null; created_at: string };
export type IncidentDetail = Incident & { timeline: TimelineEvent[]; postmortem: null | { summary: string; root_cause: string; impact: string; action_items: string } };
export type Deployment = { id: number; service_id: number; version: string; environment: string; status: string; notes: string; rollback_of_id: number | null; created_at: string };
export type User = Me & { is_active: boolean };
export type Team = { id: number; name: string; members: { id: number; name: string }[] };

export const LEVEL = { member: 10, manager: 50, admin: 100 } as const;
const KEY = "of.token";
export const token = { get: () => localStorage.getItem(KEY), set: (t: string) => localStorage.setItem(KEY, t), clear: () => localStorage.removeItem(KEY) };

export class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", ...(token.get() ? { Authorization: `Bearer ${token.get()}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401) token.clear();
    const detail = data?.detail;
    throw new ApiError(res.status, Array.isArray(detail) ? detail.map((d: { msg: string }) => d.msg).join("; ") : detail ?? res.statusText);
  }
  return data as T;
}

// Org-scoped live events: any change -> callers refetch (the API is the source of truth).
export function subscribe(onEvent: (e: { kind: string }) => void): () => void {
  let ws: WebSocket | undefined;
  let stopped = false;
  const connect = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/events?token=${token.get()}`);
    ws.onmessage = (m) => { const e = JSON.parse(m.data); if (e.kind !== "ping" && e.kind !== "connected") onEvent(e); };
    ws.onclose = () => { if (!stopped) setTimeout(connect, 3000); };
  };
  connect();
  return () => { stopped = true; ws?.close(); };
}
