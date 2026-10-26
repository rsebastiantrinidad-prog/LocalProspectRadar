// Tipos y llamadas a la API de FastAPI. Las rutas son relativas: en desarrollo Vite las pasa a :8000 y
// en producción la misma API sirve el front.

export type RunStatus = "running" | "done" | "stopped" | "error";

export interface Search {
  id: number;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  categories: string[];
  zone: string;
  label: string | null;    // nombre puesto a mano (vacío = se muestra la zona)
  params: SearchParams;
  results_count: number;
  no_web_count?: number; // sin sitio propio: sin web, solo redes o agregador
}

// Parámetros guardados de una búsqueda (sirven para redibujar su zona y repetirla).
export interface SearchParams {
  limit?: number;
  min_reviews?: number;           // rango de reseñas en Google (0 = sin mínimo)
  max_reviews?: number | null;    // null = sin tope
  min_rating?: number | null;     // estrellas (1 a 5); null = sin límite
  max_rating?: number | null;
  radius_km?: number;
  step_km?: number;
  zoom?: number;
  location?: string | null;
  lat?: number | null;
  lon?: number | null;
  bbox?: string | null; // "min_lat,max_lat,min_lon,max_lon"
  shape?: "circle" | "square" | null;
  side_km?: number | null;
}

export interface AppConfig {
  default_categories: string[];
  defaults: { limit: number; step_km: number; zoom: number; radius_km: number };
  limits: { max_results: number; max_radius_km: number; min_step_km: number; max_step_km: number };
  website_labels: Record<WebsiteType, string>;
}

export type WebsiteType = "none" | "social_media" | "aggregator" | "custom_domain";

export interface SampleReview {
  stars: number | null;
  date: string | null;
  text: string | null;
  owner_replied: boolean;
}

export interface Reputation {
  stars: Record<string, number>;
  total: number;
  negative_ratio: number | null;
  positive_ratio: number | null;
  topics: { topic: string; count: number }[];
  reviews: SampleReview[];
}

// Nota de un prospecto: queda en su historial con la fecha; si se corrige, también la fecha de edición.
export interface ProspectNote { id: number; text: string; created_at: string; updated_at: string | null }

// Puntaje de prospección: necesidad digital × propensión a comprar (ver gmaps_scraper/pipeline/prospect_score.py)
export type Quadrant = "ideal" | "educar" | "mejora" | "descartar";
export type InstagramState = "activo" | "poco_activo" | "no_tiene";

export interface ScoreReason {
  text: string;
  effect: "+" | "-" | "?";   // suma, resta, sin dato (no cuenta)
}

export interface ProspectScore {
  priority: number | null;
  quadrant: Quadrant | null;
  need: number | null;
  need_confidence: number;      // 0 a 1: qué parte de las señales se conoce
  need_reasons: ScoreReason[];
  propensity: number | null;
  propensity_confidence: number;
  propensity_reasons: ScoreReason[];
}

// Seguimiento de Mis prospectos (v1.1): prioridad y tags a mano, fecha de volver a contactar y avisos.
export type Priority = "alta" | "media" | "baja";

export interface FollowUp {
  kind: "due" | "stale";           // due = llegó la fecha agendada; stale = más de 48 h sin novedades
  date?: string | null;            // due: el día agendado
  days_late?: number | null;       // due: 0 = hoy
  since?: string | null;           // stale: la última novedad
  hours?: number | null;           // stale: horas desde la última novedad
}

export interface FollowUps {
  count: number;
  due: number;
  stale: number;
  items: {
    id: string; name: string; status: ProspectStatus; priority: Priority | null;
    list_id?: number | null; list_name?: string | null; follow_up: FollowUp;
  }[];
}

// Un contacto del prospecto, además del teléfono que trajo Maps (cargado a mano o leído de un texto pegado).
export type ContactKind = "email" | "phone" | "whatsapp" | "instagram" | "facebook" | "web" | "other";

export interface Contact {
  id: number;
  kind: ContactKind;
  value: string;
  label: string | null;
  source: string;                  // manual | pegado
  created_at: string;
}

export interface ContactDraft {
  kind: ContactKind;
  value: string;
  label?: string | null;
}

export interface ParsedContact extends ContactDraft {
  exists: boolean;                 // ya está cargado
}

// Una columna del tablero. Cada lista tiene las suyas; `key` es lo que se guarda como estado y no cambia aunque
// se la renombre. La de entrada (`entry`) es donde caen los nuevos; las abiertas (`open`) piden seguimiento.
export interface BoardStage {
  id: number | null;
  key: string;
  label: string;
  color: string;
  help: string | null;
  position: number;
  open: boolean;
  entry: boolean;
  count: number;
}

// Un mensaje guardado de una lista (para WhatsApp o mail). El texto puede llevar {nombre}, {rubro}, etc., que se
// completan con los datos del prospecto al usarlo.
export type TemplateChannel = "whatsapp" | "email" | "both";

export interface ListTemplate {
  id: number;
  list_id: number;
  name: string;
  channel: TemplateChannel;
  subject: string | null;
  body: string;
  position: number;
  created_at: string;
  updated_at: string | null;
}

export interface TemplateDraft {
  name: string;
  channel: TemplateChannel;
  subject: string;
  body: string;
}

// Listas (solapas) de Mis prospectos: cada prospecto está en una sola.
export interface ProspectList {
  id: number;
  name: string;
  description: string | null;
  position: number;
  created_at: string;
  count: number;
  stages?: BoardStage[];           // sus columnas, en orden
  templates?: ListTemplate[];      // sus mensajes guardados, en orden
}

// Lo que ya estaba guardado en otra lista y no se mudó (para preguntar si moverlo).
export interface Elsewhere {
  id: string;
  name: string;
  list_id: number | null;
  list_name: string | null;
}

export interface SaveReport {
  saved: number;
  list_id: number | null;
  new: number;
  moved: number;
  elsewhere: Elsewhere[];
}

export interface Lead {
  id: string;
  name: string;
  query_category: string;
  detected_category: string | null;
  address: string | null;
  phone: string | null;
  raw_website: string | null;
  website_type: WebsiteType;
  rating: number | null;
  reviews_count: number;
  latitude: number | null;
  longitude: number | null;
  maps_url: string | null;
  lead_score: number;
  distance_km: number | null;
  saved?: boolean | null;
  saved_list_id?: number | null;   // en resultados: en qué lista de Mis prospectos ya está
  list_id?: number | null;         // en Mis prospectos: su lista
  list_name?: string | null;
  reputation?: Reputation | null;
  maps_profile?: Record<string, boolean> | null;
  instagram?: InstagramState | null;       // revisado a mano
  prospect_score?: ProspectScore | null;
  // solo en Mis prospectos
  status?: ProspectStatus;
  status_label?: string | null;    // el nombre de esa columna en su lista
  note?: string | null;            // la última nota
  note_at?: string | null;         // cuándo se escribió (o editó) la última nota
  notes_count?: number;
  notes_text?: string | null;      // el texto de todas las notas (para buscar)
  contacts?: Contact[];            // mails, teléfonos, WhatsApp y redes además del teléfono de Maps
  status_updated_at?: string | null;
  priority?: Priority | null;
  tags?: string[] | null;
  next_contact?: string | null;    // AAAA-MM-DD
  follow_up?: FollowUp | null;
}

// La clave de una columna de la lista del prospecto (las de siempre: pendiente, contactado, propuesta, cerrado,
// rechazado, freezado; más las que agregues).
export type ProspectStatus = string;

export interface ProspectEvent {
  status: ProspectStatus;
  detail: string | null;
  at: string;
}

export interface ZoneIn {
  mode: "coord";
  coord: string;
  shape: "circle";
  radius_km: number;
}

export interface ZonePreview {
  center: [number, number] | null;
  shape: "circle" | "square" | "bbox";
  radius_km: number | null;
  bbox: [number, number, number, number] | null;
  points: [number, number][];
  points_total: number;
  categories: number;
  searches: number;
  label: string;
}

export interface SearchIn {
  categories: string[];
  zone: ZoneIn;
  limit: number;
  min_reviews: number;
  max_reviews: number | null;
  min_rating: number | null;
  max_rating: number | null;
  step_km: number;
  zoom: number;
  with_reputation: boolean;
  show_browser: boolean;
}

// Estado en vivo de una búsqueda (eventos `snapshot` y `progress`).
export interface SearchProgress {
  run_id: number;
  status: "running" | "stopping";
  limit: number;
  results: number;
  phase: string;
  problems: number;
  stopping: boolean;
  category: string | null;
  search: { current: number; total: number };
  cards: { current: number; total: number };
}

export interface Activity {
  ts: string;
  kind: string;
  text: string;
}

// Si Groq cortó por cupo diario: desde cuándo y hasta cuándo se espera el próximo intento.
export interface GroqQuota { since: string; until: string; daily_limit: number | null }

// Cuenta propia de lo que queda del cupo diario de Groq (Groq no lo informa).
export interface GroqBudget { daily_limit: number; available: number; per_hour: number; calibrated: boolean }

export interface Integrations {
  apify: { configured: boolean };
  groq: { configured: boolean; model: string | null; quota?: GroqQuota | null; budget?: GroqBudget | null };
}

// ¿Entra el análisis en el cupo de hoy? Si no, cuánto tardaría lo que falta y cómo achicarlo.
export interface GroqPlan extends GroqBudget {
  tokens_per_review: number;
  reviews: number;            // reseñas a clasificar (tope)
  tokens_needed: number;
  fits: boolean;
  reviews_now: number;        // cuántas entran ahora
  extra_s: number;            // si arranca igual: lo que no entra avanza al ritmo de la recarga
  wait_s: number | null;      // o esperar a tener el cupo para todo (null: no entra ni con un día de cupo)
  suggest: { max_businesses: number | null; reviews_per_business: number | null } | null;
}

// Análisis del sector: un rubro alrededor de un punto. El análisis releva sus propios negocios en Maps.
export interface SectorIn {
  category: string;
  coord: string;
  radius_km: number;
  discover_limit: number;
  max_businesses: number;
  reviews_per_business: number;
  max_stars: number;
  min_negatives: number;
}

export interface SectorEstimate {
  search_points: number;
  max_reviews: number;
  max_cost_usd: number;
  suggested_max_cost_usd: number;
  minutes: { discover: number; analysis: number; total: number };
  integrations: { apify: boolean; groq: boolean };
  busy: { search: boolean; deep: number | null };
  groq?: GroqPlan;
}

export type Stage = "discover" | "fetch" | "classify" | "merge" | "report" | "done";

export interface DeepProgress {
  stage?: Stage;
  discover?: { found: number; limit: number; phase?: string; search: { current: number; total: number } };
  fetch?: { runs_done: number; runs_total: number; reviews: number; cost_usd: number };
  classify?: {
    done: number; total: number; tokens?: number; elapsed_s?: number; per_minute?: number | null; eta_s?: number | null;
    // esperando cupo de Groq: "at" = empezó esta espera, "until" = próximo intento, "since" = empezó la racha
    paused?: { reason: "daily" | "minute"; since: string; at: string; until: string };
    // una vez sin cupo diario, el ritmo real lo pone la recarga del cupo
    quota?: { daily_limit: number | null; since: string; tokens_per_review?: number; reviews_per_hour?: number; eta_s?: number };
  };
  fetch_errors?: string[];
}

export interface Quote {
  text: string;
  business: string;
  stars: number | null;
  gravity: number;
  date: string | null;
  review_id: string;
  label?: string;
}

export type Scope = "sector" | "varios" | "concentrado" | "un negocio";

export interface ReportProblem {
  theme: string;
  theme_title: string;
  problem: string;
  reviews: number;
  share_reviews: number | null;
  businesses: number;
  share_businesses: number;
  scope: Scope;
  top_business: { name: string; share: number };
  gravity_avg: number;
  severe: number;
  recent: number;
  last_seen: string | null;
  variants: string[];
  quotes: Quote[];
}

export interface ReportTheme {
  theme: string;
  title: string;
  reviews: number;
  share_reviews: number | null;
  businesses: number;
  share_businesses: number | null;
  severe_share: number | null;
  problems: string[];
  single_mentions: number;
}

export interface ReportBusiness {
  lead_id: string;
  name: string;
  reviews: number;
  with_problems: number;
  share_with_problems: number | null;
  negative_ratio: number | null;
  top_problems: string[];
  themes: Record<string, number>;
}

export interface DeepReport {
  sector: string;
  generated_at: string;
  coverage: {
    businesses: number;
    reviews: number;
    reviews_with_problems: number;
    problems: number;
    groups: number;
    from: string | null;
    to: string | null;
    recent_reviews: number;
  };
  themes: ReportTheme[];
  problems: ReportProblem[];
  businesses: ReportBusiness[];
  run: {
    cost_usd: number; stopped: boolean; model: string | null; classified: number; failed: number; tokens: number;
    skipped_classification?: boolean; // se pasó al informe sin esperar el cupo de Groq
    pending_reviews?: number;         // reseñas que quedaron por clasificar
    merge_pending?: boolean;          // la unificación de etiquetas quedó para cuando se reanude
  };
  discovery?: { found: number; with_reputation: number; analyzed: number; left_out_for_budget: number; skipped: Record<string, number> };
}

export interface DeepRun {
  id: number;
  created_at: string;
  finished_at: string | null;
  status: RunStatus;
  params: Partial<SectorIn> & { sector: string; max_cost_usd: number; lead_ids: string[]; lat?: number; lon?: number };
  progress: DeepProgress | null;
  report?: DeepReport | null;
  error: string | null;
  cost_usd: number;
}

// Panel del sector: todo lo capturado en los análisis, para cruzar y filtrar en el navegador.
export interface DashBusiness {
  id: string;
  name: string;
  sector: string;
  reviews_total: number;
  negative_ratio: number | null;
  positive_ratio: number | null;
  analyzed: number;
  website_type: WebsiteType | null;
  website: string | null;
  rating: number | null;
  phone: string | null;
  address: string | null;
  category: string | null;
  lat: number | null;
  lon: number | null;
  maps_url: string | null;
  fetched_at: string | null; // hasta qué día llegan sus reseñas (AAAA-MM-DD)
  saved: boolean;            // ya está en Mis prospectos
}

// [id de reseña, negocio, estrellas, mes AAAA-MM, respondió el dueño, [[tema, problema, gravedad]]]
export type DashReview = [string, string, number, string | null, boolean, [string, string, number][]];

export interface DashboardData {
  themes: { key: string; title: string }[];
  sectors: string[];
  businesses: DashBusiness[];
  reviews: DashReview[];
}

// Datos públicos para cruzar con el panel: precios del rubro (IPC del INDEC) y mercado en la zona (CEP XXI).
export type PublicSource = "precios" | "mercado";

export interface PublicPrices {
  region: string;
  chapter: string;
  last_month: string;
  yoy: number | null;
  yoy_general: number | null;
  mom: number | null;
  mom_general: number | null;
  series: [string, number, number][]; // [mes, índice del rubro, índice general], los dos en 100 al comienzo
}

export interface PublicMarket {
  department: string;
  province: string;
  year: number;
  prev_year: number | null;
  rubro: string | null;
  guessed: boolean;
  activities: { code: number; name: string; establishments: number; prev_establishments: number | null; employment: number }[];
  establishments: number;
  prev_establishments: number | null;
  employment: number;
  employees_per_establishment: number | null;
}

export interface Failed { error: string }

export interface SectorContext {
  sector: string;
  zone: { provincia: string; departamento: string | null; municipio: string | null; region: string | null } | null;
  rubro: { label: string; ipc_chapter: string | null } | null;
  precios?: PublicPrices | Failed;
  mercado?: PublicMarket | Failed;
}

export interface PublicSourceInfo { title: string; publisher: string; url: string; note: string }

export interface ContextResponse {
  sources: Partial<Record<PublicSource, PublicSourceInfo>>;
  sectors: SectorContext[];
}

export function failed<T extends object>(x: T | Failed | undefined): x is Failed {
  return !!x && "error" in x;
}

export interface EvidenceQuote extends Quote {
  sector: string;
  theme: string;
  problem: string;
  lead_id: string;
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

function detailMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // errores de validación de FastAPI: [{loc, msg}, ...]; los de pydantic vienen con "Value error, " adelante
    return detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d)).replace(/^Value error, /, ""))
      .join(" · ");
  }
  return "Error inesperado de la API";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  } catch {
    throw new ApiError("No se pudo conectar con la API. ¿Está corriendo en http://127.0.0.1:8000?", 0);
  }
  if (!response.ok) {
    let message = response.statusText || `Error ${response.status}`;
    try {
      message = detailMessage((await response.json()).detail);
    } catch {
      /* respuesta sin JSON */
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return null as T;
  return response.json() as Promise<T>;
}

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  integrations: () => request<Integrations>("/api/integrations"),
  config: () => request<AppConfig>("/api/config"),
  searches: () => request<Search[]>("/api/searches"),
  search: (id: number) => request<Search>(`/api/searches/${id}`),
  active: () => request<{ active: SearchProgress | null }>("/api/active"),
  zonePreview: (body: { zone: ZoneIn; step_km: number; categories: string[] }) =>
    request<ZonePreview>("/api/zone/preview", post(body)),
  startSearch: (body: SearchIn) => request<Search>("/api/searches", post(body)),
  stopSearch: (id: number) => request<{ stopping: boolean }>(`/api/searches/${id}/stop`, post({})),
  deleteSearch: (id: number) => request<null>(`/api/searches/${id}`, { method: "DELETE" }),
  renameSearch: (id: number, label: string) =>
    request<Search>(`/api/searches/${id}`, { method: "PATCH", body: JSON.stringify({ label }) }),
  results: (id: number) => request<Lead[]>(`/api/searches/${id}/results`),
  saveResults: (id: number, ids: string[], list_id?: number | null, move_existing = false) =>
    request<SaveReport>(`/api/searches/${id}/save`, post({ ids, list_id: list_id ?? null, move_existing })),
  prospects: () => request<Lead[]>("/api/prospects"),
  addContact: (id: string, body: ContactDraft) =>
    request<Contact>(`/api/prospects/${encodeURIComponent(id)}/contacts`, post(body)),
  deleteContact: (id: string, contactId: number) =>
    request<{ removed: number }>(`/api/prospects/${encodeURIComponent(id)}/contacts/${contactId}`, { method: "DELETE" }),
  // lee un texto pegado (no guarda nada) y suma los elegidos
  parseContacts: (id: string, text: string) =>
    request<ParsedContact[]>(`/api/prospects/${encodeURIComponent(id)}/contacts/parse`, post({ text })),
  importContacts: (id: string, items: ContactDraft[], source: "pegado" | "web" = "pegado") =>
    request<{ added: number; skipped: number; contacts: Contact[] }>(`/api/prospects/${encodeURIComponent(id)}/contacts/import`, post({ items, source })),
  // lee su sitio web (inicio y páginas de contacto) y devuelve lo que encuentra, sin guardar
  contactsFromWeb: (id: string, url?: string | null) =>
    request<{ url: string; pages: number; contacts: ParsedContact[] }>(`/api/prospects/${encodeURIComponent(id)}/contacts/from-web`, post({ url: url ?? null })),
  prospectNotes: (id: string) => request<ProspectNote[]>(`/api/prospects/${encodeURIComponent(id)}/notes`),
  addNote: (id: string, text: string) => request<ProspectNote>(`/api/prospects/${encodeURIComponent(id)}/notes`, post({ text })),
  editNote: (id: string, noteId: number, text: string) =>
    request<ProspectNote>(`/api/prospects/${encodeURIComponent(id)}/notes/${noteId}`, { method: "PATCH", body: JSON.stringify({ text }) }),
  updateProspect: (id: string, body: {
    status?: ProspectStatus; note?: string; instagram?: InstagramState | "";
    priority?: Priority | ""; tags?: string[]; next_contact?: string;
  }) => request<Lead>(`/api/prospects/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  prospect: (id: string) => request<Lead>(`/api/prospects/${encodeURIComponent(id)}`),
  followUps: () => request<FollowUps>("/api/prospects/follow-ups"),
  prospectEvents: (id: string) => request<ProspectEvent[]>(`/api/prospects/${encodeURIComponent(id)}/events`),
  removeProspects: (ids: string[]) => request<{ removed: number }>("/api/prospects/remove", post({ ids })),
  // agrega un negocio puntual a partir del link de su ficha de Maps, sin pasar por una búsqueda
  importProspect: (url: string, list_id?: number | null, move_existing = false) =>
    request<Lead>("/api/prospects/import", post({ url, list_id: list_id ?? null, move_existing })),
  lists: () => request<ProspectList[]>("/api/prospect-lists"),
  createList: (name: string, description: string) =>
    request<ProspectList>("/api/prospect-lists", post({ name, description })),
  updateList: (id: number, body: { name?: string; description?: string }) =>
    request<ProspectList>(`/api/prospect-lists/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteList: (id: number, opts: { move_to?: number; delete_prospects?: boolean }) =>
    request<{ moved: number; deleted: number }>(`/api/prospect-lists/${id}?${new URLSearchParams(
      opts.move_to != null ? { move_to: String(opts.move_to) } : { delete_prospects: String(!!opts.delete_prospects) })}`,
    { method: "DELETE" }),
  moveProspects: (ids: string[], list_id: number) => request<{ moved: number }>("/api/prospects/move", post({ ids, list_id })),
  // mensajes guardados de una lista: cada cambio devuelve la lista con sus mensajes
  createTemplate: (listId: number, body: TemplateDraft) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/templates`, post(body)),
  updateTemplate: (listId: number, templateId: number, body: Partial<TemplateDraft>) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/templates/${templateId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTemplate: (listId: number, templateId: number) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/templates/${templateId}`, { method: "DELETE" }),
  reorderTemplates: (listId: number, ids: number[]) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/templates/order`, { method: "PUT", body: JSON.stringify({ ids }) }),
  copyTemplates: (listId: number, fromListId: number, ids?: number[]) =>
    request<{ copied: number; skipped: number; list: ProspectList }>(`/api/prospect-lists/${listId}/templates/copy`,
      post({ from_list_id: fromListId, ids: ids ?? null })),
  // columnas del tablero de una lista: cada cambio devuelve la lista con sus columnas
  createStage: (listId: number, body: { label: string; color?: string; open?: boolean }) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/stages`, post(body)),
  updateStage: (listId: number, stageId: number, body: { label?: string; color?: string; open?: boolean }) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/stages/${stageId}`, { method: "PATCH", body: JSON.stringify(body) }),
  reorderStages: (listId: number, ids: number[]) =>
    request<ProspectList>(`/api/prospect-lists/${listId}/stages/order`, { method: "PUT", body: JSON.stringify({ ids }) }),
  deleteStage: (listId: number, stageId: number, moveTo?: number | null) =>
    request<{ moved: number }>(`/api/prospect-lists/${listId}/stages/${stageId}${moveTo != null ? `?move_to=${moveTo}` : ""}`,
      { method: "DELETE" }),
  prospectsExportUrl: (format: "xlsx" | "csv", list_id?: number | null) =>
    `/api/prospects/export?${new URLSearchParams(list_id != null ? { format, list_id: String(list_id) } : { format })}`,
  exportUrl: (id: number, format: "xlsx" | "csv", ids: string[] = []) =>
    `/api/searches/${id}/export?${new URLSearchParams(ids.length ? { format, ids: ids.join(",") } : { format })}`,
  deepRuns: () => request<DeepRun[]>("/api/sector/deep"),
  deepRun: (id: number) => request<DeepRun>(`/api/sector/deep/${id}`),
  dashboard: () => request<DashboardData>("/api/sector/dashboard"),
  saveSectorProspects: (lead_ids: string[], list_id?: number | null, move_existing = false) =>
    request<SaveReport & { missing: string[] }>("/api/sector/prospects", post({ lead_ids, list_id: list_id ?? null, move_existing })),
  sectorContext: (body: { sources: PublicSource[]; sectors: { sector: string; lat: number | null; lon: number | null }[] }) =>
    request<ContextResponse>("/api/sector/context", post(body)),
  evidence: (body: { lead_ids: string[]; theme?: string | null; problem?: string | null; since?: string | null; max_stars?: number }) =>
    request<{ quotes: EvidenceQuote[] }>("/api/sector/evidence", post(body)),
  estimate: (body: SectorIn) => request<SectorEstimate>("/api/sector/deep/estimate", post(body)),
  start: (body: SectorIn & { max_cost_usd: number }) => request<DeepRun>("/api/sector/deep", post(body)),
  stop: (id: number) => request<{ id: number; stopping: boolean }>(`/api/sector/deep/${id}/stop`, post({})),
  resume: (id: number) => request<DeepRun>(`/api/sector/deep/${id}/resume`, post({})),
  skip: (id: number) => request<{ id: number; skipping: boolean }>(`/api/sector/deep/${id}/skip`, post({})),
  problem: (id: number, theme: string, problem: string) =>
    request<{ theme: string; problem: string; quotes: Quote[] }>(
      `/api/sector/deep/${id}/problem?${new URLSearchParams({ theme, problem })}`,
    ),
};
