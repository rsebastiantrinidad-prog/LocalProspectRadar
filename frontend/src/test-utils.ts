import { vi } from "vitest";

// API falsa para los tests: cada ruta "MÉTODO /ruta" responde con un handler o una lista de handlers
// (se usan en orden y el último se repite). Devuelve el registro de llamadas.
export type Handler = (body: unknown, url: URL) => { status?: number; json: unknown };

export function mockApi(routes: Record<string, Handler | Handler[]>) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const queues = new Map(Object.entries(routes).map(([k, v]) => [k, Array.isArray(v) ? [...v] : [v]]));
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path: url.pathname, body });
    const queue = queues.get(`${method} ${url.pathname}`);
    if (!queue) return { ok: false, status: 404, statusText: "Not Found", json: async () => ({ detail: `sin ruta ${url.pathname}` }) };
    const handler = queue.length > 1 ? queue.shift()! : queue[0];
    const { status = 200, json } = handler(body, url);
    return { ok: status < 400, status, statusText: "", json: async () => json };
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

// EventSource falso: el test emite los eventos del servidor a mano.
export class FakeEventSource {
  static CLOSED = 2;
  static instances: FakeEventSource[] = [];
  readyState = 1;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>();

  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }

  emit(type: string, data: unknown) {
    for (const fn of this.listeners.get(type) ?? []) fn({ data: JSON.stringify(data) } as MessageEvent);
  }

  close() {
    this.readyState = FakeEventSource.CLOSED;
  }
}
