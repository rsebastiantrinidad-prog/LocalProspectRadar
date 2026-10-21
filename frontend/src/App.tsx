import { useEffect, useState, type ReactNode } from "react";

import { api, type FollowUps, type GroqQuota, type Integrations } from "./api";
import { clock } from "./format";
import { DeepPage } from "./deep/DeepPage";
import { FOLLOW_UPS_CHANGED, followUpText } from "./prospects/followup";
import { ProspectsPage } from "./prospects/ProspectsPage";
import { SearchesPage } from "./search/SearchesPage";
import { SearchPage } from "./search/SearchPage";
import { SearchRunPage } from "./search/SearchRunPage";

// Rutas por hash (#/busquedas/12, #/sector/3): una recarga mantiene abierto lo que estabas viendo y no
// hace falta configurar nada en el servidor.
export type Page = "buscar" | "busquedas" | "prospectos" | "sector";
export type Sub = "nuevo" | "analisis" | "seguimiento";
export type Go = (page: Page, id?: number | Sub | null) => void;

export interface Route {
  page: Page;
  runId: number | null;
  sub?: Sub | null;
}

export function parseHash(hash: string): Route {
  const match = hash.match(/^#\/(buscar|busquedas|prospectos|sector)(?:\/(\d+|nuevo|analisis|seguimiento))?/);
  const tail = match?.[2];
  const route: Route = { page: (match?.[1] as Page) ?? "buscar", runId: tail && /^\d+$/.test(tail) ? Number(tail) : null };
  if (tail && !/^\d+$/.test(tail)) route.sub = tail as Sub;
  return route;
}

export const go: Go = (page, id) => {
  window.location.hash = id == null ? `#/${page}` : `#/${page}/${id}`;
};

function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

// Íconos simples en línea (sin librerías): trazo de 1.8 px, toman el color del texto.
const ICONS: Record<Page, ReactNode> = {
  buscar: <><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></>,
  busquedas: <><path d="M4 6h16M4 12h16M4 18h10" /></>,
  prospectos: <><rect x="3.5" y="4" width="5" height="16" rx="1.2" /><rect x="10" y="4" width="5" height="11" rx="1.2" /><rect x="16.5" y="4" width="4" height="7" rx="1.2" /></>,
  sector: <><path d="M4 20V10M10 20V4M16 20v-7M21 20H3" /></>,
};

const PAGES: { page: Page; label: string }[] = [
  { page: "buscar", label: "Buscar negocios" },
  { page: "busquedas", label: "Búsquedas" },
  { page: "prospectos", label: "Mis prospectos" },
  { page: "sector", label: "Análisis del sector" },
];

export const INTEGRATIONS_POLL_MS = 20_000;

// Estado de la API y de los servicios externos, consultado cada tanto: si Groq se queda sin cupo diario
// tiene que verse aunque la página esté abierta hace horas.
function useIntegrations() {
  const [integrations, setIntegrations] = useState<Integrations | null>(null);
  const [apiDown, setApiDown] = useState(false);
  useEffect(() => {
    let alive = true;
    const load = () => api.integrations()
      .then((i) => { if (alive) { setIntegrations(i); setApiDown(false); } })
      .catch(() => alive && setApiDown(true));
    load();
    const timer = setInterval(load, INTEGRATIONS_POLL_MS);
    return () => { alive = false; clearInterval(timer); };
  }, []);
  return { integrations, apiDown };
}

export const FOLLOW_UPS_POLL_MS = 60_000;

// Prospectos que piden seguimiento hoy: se cuentan al abrir la app, cada minuto y cada vez que cambia algo en el
// tablero (una nota, una columna, una fecha).
function useFollowUps(apiDown: boolean) {
  const [followUps, setFollowUps] = useState<FollowUps | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => api.followUps().then((f) => alive && setFollowUps(f)).catch(() => undefined);
    load();
    const timer = setInterval(load, FOLLOW_UPS_POLL_MS);
    window.addEventListener(FOLLOW_UPS_CHANGED, load);
    return () => { alive = false; clearInterval(timer); window.removeEventListener(FOLLOW_UPS_CHANGED, load); };
  }, [apiDown]); // si la API vuelve, se recuenta enseguida
  return followUps;
}

const FOLLOW_UPS_SEEN = "lpr.followups.seen";

// Aviso al abrir la app (una vez por sesión, salvo que aparezcan prospectos nuevos para seguir).
function FollowUpToast({ followUps, page }: { followUps: FollowUps | null; page: Page }) {
  const key = followUps?.items.map((i) => `${i.id}:${i.follow_up.kind}`).sort().join("|") ?? "";
  const [seen, setSeen] = useState<string | null>(() => {
    try { return sessionStorage.getItem(FOLLOW_UPS_SEEN); } catch { return null; }
  });
  if (!followUps?.count || seen === key || page === "prospectos") return null;
  const close = () => {
    setSeen(key);
    try { sessionStorage.setItem(FOLLOW_UPS_SEEN, key); } catch { /* sin almacenamiento */ }
  };
  const first = followUps.items.slice(0, 3);
  return (
    <div className="toast followup" role="status" aria-label="Prospectos para seguir">
      <div className="stack" style={{ gap: 4 }}>
        <strong>{followUps.count === 1 ? "Un prospecto pide seguimiento" : `${followUps.count} prospectos piden seguimiento`}</strong>
        <ul className="toast-list">
          {first.map((i) => <li key={i.id}>{i.name}: {followUpText(i.follow_up).toLowerCase()}</li>)}
          {followUps.count > first.length && <li>y {followUps.count - first.length} más</li>}
        </ul>
        <a href="#/prospectos/seguimiento" onClick={close}>Verlos en Mis prospectos</a>
      </div>
      <button className="btn btn-ghost btn-sm" onClick={close} aria-label="Cerrar aviso de seguimiento">✕</button>
    </div>
  );
}

const SIDEBAR_KEY = "lpr.sidebar.collapsed";

// Menú colapsable (para pantalla dividida): se recuerda entre visitas.
function useCollapsed(): [boolean, () => void] {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem(SIDEBAR_KEY) === "1"; } catch { return false; }
  });
  const toggle = () => setCollapsed((c) => {
    try { localStorage.setItem(SIDEBAR_KEY, c ? "0" : "1"); } catch { /* sin almacenamiento */ }
    return !c;
  });
  return [collapsed, toggle];
}

const QUOTA_SEEN = "lpr.quota.seen";

// Aviso global: el análisis del sector no avanza aunque la API esté conectada.
function QuotaToast({ quota }: { quota: GroqQuota | null | undefined }) {
  const [seen, setSeen] = useState<string | null>(() => {
    try { return sessionStorage.getItem(QUOTA_SEEN); } catch { return null; }
  });
  if (!quota || seen === quota.since) return null;
  const close = () => {
    setSeen(quota.since);
    try { sessionStorage.setItem(QUOTA_SEEN, quota.since); } catch { /* sin almacenamiento */ }
  };
  return (
    <div className="toast warning" role="status" aria-label="Sin cupo de Groq">
      <div className="stack" style={{ gap: 4 }}>
        <strong>Se terminó el cupo diario de Groq{quota.daily_limit ? ` (${quota.daily_limit.toLocaleString("es-AR")} tokens)` : ""}</strong>
        <span>El análisis del sector queda en pausa: sigue solo a medida que se recarga el cupo (próximo intento a las {clock(quota.until)}). Lo ya clasificado está guardado.</span>
        <a href="#/sector/analisis" onClick={close}>Ver el análisis en curso</a>
      </div>
      <button className="btn btn-ghost btn-sm" onClick={close} aria-label="Cerrar aviso">✕</button>
    </div>
  );
}

function Sidebar({ page, integrations, apiDown, followUps, collapsed, onToggle }: {
  page: Page;
  integrations: Integrations | null;
  apiDown: boolean;
  followUps: FollowUps | null;
  collapsed: boolean;
  onToggle: () => void;
}) {
  // colapsado, cada estado queda como un punto con su texto en el tooltip
  const line = (ok: boolean | undefined, text: ReactNode, tone?: "warn", plain?: string) => (
    <div className="status-line" title={collapsed ? plain : undefined}>
      <span className={`dot ${tone ?? (ok == null ? "" : ok ? "ok" : "bad")}`} />
      <span className="status-text">{text}</span>
    </div>
  );
  const pending = followUps?.count ?? 0;
  const quota = integrations?.groq.quota;
  const budget = integrations?.groq.configured ? integrations.groq.budget : null;
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-badge"><img src="/isotipo.png" alt="" /></div>
        <div className="brand-name">Local Prospect<span>Radar</span></div>
      </div>
      <button className="sidebar-toggle" onClick={onToggle} aria-expanded={!collapsed}
        aria-label={collapsed ? "Expandir menú" : "Colapsar menú"} title={collapsed ? "Expandir menú" : "Colapsar menú (para pantalla dividida)"}>
        <svg viewBox="0 0 24 24" aria-hidden><path d={collapsed ? "m10 6 6 6-6 6" : "m14 6-6 6 6 6"} /></svg>
      </button>
      <nav className="nav" aria-label="Secciones">
        {PAGES.map((p) => {
          const badge = p.page === "prospectos" && pending > 0 ? pending : 0;
          return (
            <a key={p.page} className={`nav-item${p.page === page ? " active" : ""}`} href={`#/${p.page}`}
              aria-current={p.page === page ? "page" : undefined}
              title={collapsed ? `${p.label}${badge ? ` · ${badge} para seguir` : ""}` : undefined}>
              <svg className="nav-icon" viewBox="0 0 24 24" aria-hidden>{ICONS[p.page]}</svg>
              <span className="nav-label">{p.label}</span>
              {badge > 0 && (
                <span className="nav-badge" aria-label={`${badge} ${badge === 1 ? "prospecto pide" : "prospectos piden"} seguimiento`}>{badge}</span>
              )}
            </a>
          );
        })}
      </nav>
      <div className="sidebar-footer">
        {apiDown ? line(false, "API sin conexión", undefined, "API sin conexión") : line(integrations ? true : undefined, "API conectada", undefined, "API conectada")}
        {line(integrations?.apify.configured, integrations?.apify.configured === false ? "Apify sin configurar" : "Apify", undefined,
          integrations?.apify.configured === false ? "Apify sin configurar" : "Apify")}
        {quota
          ? line(true, <>Groq sin cupo diario<span className="status-sub">próximo intento {clock(quota.until)}</span></>, "warn",
            `Groq sin cupo diario · próximo intento ${clock(quota.until)}`)
          : line(integrations?.groq.configured, integrations?.groq.configured === false ? "Groq sin configurar" : (
            <>
              {`Groq${integrations?.groq.model ? ` · ${integrations.groq.model.replace("openai/", "")}` : ""}`}
              {budget && <span className="status-sub">~{budget.available.toLocaleString("es-AR")} tokens disponibles hoy</span>}
            </>
          ), undefined, integrations?.groq.configured === false ? "Groq sin configurar"
            : `Groq${budget ? ` · ~${budget.available.toLocaleString("es-AR")} tokens disponibles hoy` : ""}`)}
      </div>
    </aside>
  );
}

export function App() {
  const route = useRoute();
  const { integrations, apiDown } = useIntegrations();
  const followUps = useFollowUps(apiDown);
  const [collapsed, toggleCollapsed] = useCollapsed();
  let content: ReactNode;
  if (route.page === "sector") content = <DeepPage runId={route.runId} sub={route.sub ?? null} go={go} />;
  else if (route.page === "prospectos") content = <ProspectsPage go={go} onlyFollowUps={route.sub === "seguimiento"} listId={route.runId} />;
  else if (route.page === "busquedas") content = route.runId != null ? <SearchRunPage runId={route.runId} go={go} /> : <SearchesPage go={go} />;
  else content = <SearchPage go={go} />;
  return (
    <div className={`app${collapsed ? " collapsed" : ""}`}>
      <Sidebar page={route.page} integrations={integrations} apiDown={apiDown} followUps={followUps}
        collapsed={collapsed} onToggle={toggleCollapsed} />
      <main className="main">{content}</main>
      <div className="toasts">
        <QuotaToast quota={integrations?.groq.quota} />
        <FollowUpToast followUps={followUps} page={route.page} />
      </div>
    </div>
  );
}
