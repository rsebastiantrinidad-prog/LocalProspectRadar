import { useEffect, useState, type ReactNode } from "react";

import { api, type Integrations } from "./api";
import { DeepPage } from "./deep/DeepPage";
import { ProspectsPage } from "./prospects/ProspectsPage";
import { SearchesPage } from "./search/SearchesPage";
import { SearchPage } from "./search/SearchPage";
import { SearchRunPage } from "./search/SearchRunPage";

// Rutas por hash (#/busquedas/12, #/sector/3): una recarga mantiene abierto lo que estabas viendo y no
// hace falta configurar nada en el servidor.
export type Page = "buscar" | "busquedas" | "prospectos" | "sector";
export type Sub = "nuevo" | "analisis";
export type Go = (page: Page, id?: number | Sub | null) => void;

export interface Route {
  page: Page;
  runId: number | null;
  sub?: Sub | null;
}

export function parseHash(hash: string): Route {
  const match = hash.match(/^#\/(buscar|busquedas|prospectos|sector)(?:\/(\d+|nuevo|analisis))?/);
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

function Sidebar({ page }: { page: Page }) {
  const [integrations, setIntegrations] = useState<Integrations | null>(null);
  const [apiDown, setApiDown] = useState(false);
  useEffect(() => {
    api.integrations().then(setIntegrations).catch(() => setApiDown(true));
  }, []);
  const line = (ok: boolean | undefined, text: string) => (
    <div className="status-line">
      <span className={`dot ${ok == null ? "" : ok ? "ok" : "bad"}`} />
      {text}
    </div>
  );
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-badge"><img src="/isotipo.png" alt="" /></div>
        <div className="brand-name">Local Prospect<span>Radar</span></div>
      </div>
      <nav className="nav" aria-label="Secciones">
        {PAGES.map((p) => (
          <a key={p.page} className={`nav-item${p.page === page ? " active" : ""}`} href={`#/${p.page}`}
            aria-current={p.page === page ? "page" : undefined}>
            <svg className="nav-icon" viewBox="0 0 24 24" aria-hidden>{ICONS[p.page]}</svg>
            <span>{p.label}</span>
          </a>
        ))}
      </nav>
      <div className="sidebar-footer">
        {apiDown ? line(false, "API sin conexión") : line(integrations ? true : undefined, "API conectada")}
        {line(integrations?.apify.configured, integrations?.apify.configured === false ? "Apify sin configurar" : "Apify")}
        {line(integrations?.groq.configured, integrations?.groq.configured === false ? "Groq sin configurar" : `Groq${integrations?.groq.model ? ` · ${integrations.groq.model.replace("openai/", "")}` : ""}`)}
      </div>
    </aside>
  );
}

export function App() {
  const route = useRoute();
  let content: ReactNode;
  if (route.page === "sector") content = <DeepPage runId={route.runId} sub={route.sub ?? null} go={go} />;
  else if (route.page === "prospectos") content = <ProspectsPage go={go} />;
  else if (route.page === "busquedas") content = route.runId != null ? <SearchRunPage runId={route.runId} go={go} /> : <SearchesPage go={go} />;
  else content = <SearchPage go={go} />;
  return (
    <div className="app">
      <Sidebar page={route.page} />
      <main className="main">{content}</main>
    </div>
  );
}
