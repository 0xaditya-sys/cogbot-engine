// TypeScript client for a local Cogbot server. Requires Node 22+ with fetch.
export interface Connection { url: string; token: string }
export type Mode = "plan" | "review" | "code" | "auto" | "parallel";
export interface Model { id: string; tools: boolean | null; context: number | null }
export interface Status {
  version: string;
  provider: string;
  model: string | null;
  allowApply: boolean;
  active: string | null;
  activeSessions: string[];
}
export interface Proposal { files: string[]; deleted: string[]; diff: string; findings: string[];
  status: "stale" | "pending" | "verified" | "needs-review"; blockers: string[]; test: number | null }
export interface Session { id: string; revision: number; proposal: Proposal | null }
export interface Result extends Session { answer: string }
export type Event =
  | { name: "start"; data: { id: string; revision: number; mode: Mode } }
  | { name: "tool"; data: { id: number; name: string; status: "running" | "completed" | "failed" } }
  | { name: "phase"; data: { phase: string; step: number; total: number; checks: number; files: string[] } }
  | { name: "progress"; data: { characters: number } };
type Listener = (event: Event) => void;

export class CogbotError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function path(session: Pick<Session, "id">) {
  if (!/^[a-f0-9]{32}$/.test(session.id)) throw new Error("Invalid session ID");
  return "/sessions/" + session.id;
}

async function readStream(res: Response, notify: Listener) {
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      let end: number;
      while ((end = pending.indexOf("\n\n")) >= 0) {
        const block = pending.slice(0, end);
        pending = pending.slice(end + 2);
        const match = /^event: (\w+)\ndata: (.+)$/.exec(block);
        if (!match) throw new CogbotError(502, "Malformed event");
        const name = match[1], data = JSON.parse(match[2]);
        if (name === "error") throw new CogbotError(data.status, data.error);
        if (name === "result") return data;
        notify({ name, data } as Event);
      }
    }
    throw new CogbotError(502, "Incomplete event stream. Refresh the session.");
  } finally {
    await reader.cancel();
  }
}

export class Cogbot {
  #url: string;
  #token: string;

  constructor({ url, token }: Connection) {
    if (!/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(url) || !Number(new URL(url).port || 80))
      throw new Error("Expected Cogbot loopback URL");
    this.#url = url;
    this.#token = token;
  }

  async #request<T>(method: string, route: string, data?: object, listener?: Listener): Promise<T> {
    const res = await fetch(this.#url + "/v1" + route, {
      method, redirect: "error", body: JSON.stringify(data),
      headers: {
        "Authorization": "Bearer " + this.#token,
        "Content-Type": "application/json",
        "Accept": listener ? "text/event-stream" : "application/json",
      },
    });
    if (!res.ok) throw new CogbotError(res.status, (await res.json()).error);
    return listener ? readStream(res, listener) : res.json();
  }

  status() { return this.#request<Status>("GET", "/status"); }
  async models() { return (await this.#request<{ models: string[] }>("GET", "/models")).models; }
  async catalogue() { return (await this.#request<{ models: Model[] }>("GET", "/catalogue")).models; }
  async capabilities() { return (await this.#request<{ model: Model | null }>("GET", "/capabilities")).model; }
  async sessions() {
    return (await this.#request<{ sessions: { id: string; revision: number; pending: boolean }[] }>("GET", "/sessions")).sessions;
  }
  create() { return this.#request<Session>("POST", "/sessions", {}); }
  get(s: Pick<Session, "id">) { return this.#request<Session>("GET", path(s)); }
  prompt(s: Session, text: string, mode: Mode = "plan", onEvent?: Listener) {
    return this.#request<Result>("POST", path(s) + "/prompt", { revision: s.revision, mode, text }, onEvent);
  }
  apply(s: Session, confirm: true) {
    return this.#request<Session>("POST", path(s) + "/apply", { revision: s.revision, confirm });
  }
  fork(s: Session) {
    return this.#request<Session>("POST", path(s) + "/fork", { revision: s.revision });
  }
  select(s: Session, files: string[]) {
    return this.#request<Session>("POST", path(s) + "/select", { revision: s.revision, files });
  }
  retry(s: Session, onEvent?: Listener) {
    return this.#request<Result>("POST", path(s) + "/retry", { revision: s.revision }, onEvent);
  }
  cancel(s: Session) {
    return this.#request<{ cancelling: true }>("POST", path(s) + "/cancel", { revision: s.revision });
  }
  discard(s: Session) {
    return this.#request<Session>("POST", path(s) + "/discard", { revision: s.revision });
  }
  close(s: Session) {
    return this.#request<{ closed: true }>("DELETE", path(s), { revision: s.revision });
  }
  shutdown() { return this.#request<{ stopped: true }>("POST", "/shutdown", {}); }
}
