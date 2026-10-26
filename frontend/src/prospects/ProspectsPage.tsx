import { useCallback, useEffect, useMemo, useState, type DragEvent } from "react";

import { api, type Lead, type Priority, type ProspectList, type ProspectStatus, type Quadrant, type BoardStage } from "../api";
import type { Go } from "../App";
import { Alert, Spinner } from "../components/ui";
import { num, pct, plural } from "../format";
import { WEB } from "../search/web";
import { AddProspectDialog } from "./AddProspectDialog";
import { addDays, allTags, dayText, FollowUpBadge, notifyFollowUps, PRIORITIES, PRIORITY_ORDER, PriorityChip, priorityRank } from "./followup";
import { DeleteListDialog, ListDialog, rememberList, useLists } from "./lists";
import { ProspectDrawer } from "./ProspectDrawer";
import { removeWarning } from "./remove";
import { matchesQuery } from "./search";
import { QUADRANT_ORDER, QUADRANTS, QuadrantChip } from "./score";
import { ColumnsDialog, useCollapsed } from "./stages";
import { TemplatesDialog } from "./templates";
import { daysSince, entryOf, mergedStages, STATUSES, stagesOf } from "./statuses";

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function Card({ lead, listName, onOpen, onRemove, onDragStart, onDragEnd }: {
  lead: Lead; listName?: string | null; onOpen: () => void; onRemove: () => void;
  onDragStart: (e: DragEvent) => void; onDragEnd: () => void;
}) {
  const rep = lead.reputation;
  const since = daysSince(lead.status_updated_at);
  return (
    <div className="kanban-card-wrap">
    <button className="kanban-card" draggable onDragStart={onDragStart} onDragEnd={onDragEnd} onClick={onOpen} aria-label={`Abrir ${lead.name}`}>
      <span className="kanban-card-title">{lead.name}</span>
      {listName && <span className="list-tag" title="Lista">{listName}</span>}
      <span className="small faint">{lead.detected_category ?? lead.query_category}</span>
      <span className="row wrap" style={{ gap: 6 }}>
        <PriorityChip priority={lead.priority} />
        <QuadrantChip score={lead.prospect_score} withPriority />
        <span className={`chip ${WEB[lead.website_type].chip}`}>{WEB[lead.website_type].label}</span>
        {rep?.total ? <span className={`chip${(rep.negative_ratio ?? 0) >= 0.15 ? " orange" : ""}`}>{pct(rep.negative_ratio)} quejas</span> : null}
        {lead.contacts?.some((c) => c.kind === "email") && <span className="chip" title="Tiene mail cargado">✉ mail</span>}
      </span>
      {lead.follow_up ? <FollowUpBadge followUp={lead.follow_up} /> : lead.next_contact && lead.next_contact > addDays(0) ? (
        <span className="small faint">Volver a contactar {dayText(lead.next_contact)}</span>
      ) : null}
      {(lead.tags?.length ?? 0) > 0 && (
        <span className="kanban-card-tags">{lead.tags!.map((t) => <span key={t} className="tag">{t}</span>)}</span>
      )}
      {(lead.phone || since) && (
        <span className="kanban-card-foot small muted">
          <span>{lead.phone ?? ""}</span>
          {since && <span className="faint">{since}</span>}
        </span>
      )}
      {lead.note && (
        <span className="kanban-card-notes">
          {lead.note_at && <span className="kanban-card-note-at faint">Última nota {daysSince(lead.note_at)}{(lead.notes_count ?? 0) > 1 ? ` · ${lead.notes_count} notas` : ""}</span>}
          <span className="kanban-card-note small">{lead.note}</span>
        </span>
      )}
    </button>
    <button className="kanban-card-x" onClick={onRemove} aria-label={`Quitar ${lead.name} de Mis prospectos`}
      title="Quitar de Mis prospectos (irreversible)">✕</button>
    </div>
  );
}

export function ProspectsPage({ go, onlyFollowUps = false, listId = null }: {
  go: Go;
  onlyFollowUps?: boolean;
  listId?: number | null;                    // la solapa abierta (#/prospectos/3); sin lista = "Todas"
}) {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [category, setCategory] = useState("");
  const [quadrant, setQuadrant] = useState<Quadrant | null>(null);
  const [priority, setPriority] = useState<Priority | "none" | "">("");
  const [tag, setTag] = useState("");
  const [followUps, setFollowUps] = useState(onlyFollowUps);
  useEffect(() => setFollowUps(onlyFollowUps), [onlyFollowUps]); // desde el aviso del menú
  const [openId, setOpenId] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState<ProspectStatus | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [editing, setEditing] = useState<ProspectList | "new" | null>(null);
  const [deleting, setDeleting] = useState<ProspectList | null>(null);
  const [columnsOpen, setColumnsOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [dragging, setDragging] = useState<Lead | null>(null);
  const { lists } = useLists();
  const active = listId != null ? lists?.find((l) => l.id === listId) ?? null : null;
  useEffect(() => rememberList(active?.id), [active?.id]); // al guardar se propone la última lista que miraste

  const reloadLeads = useCallback(() => {
    api.prospects().then(setLeads).catch((e) => setError(errorText(e)));
  }, []);
  useEffect(reloadLeads, [reloadLeads]);

  const listNames = useMemo(() => new Map((lists ?? []).map((l) => [l.id, l.name])), [lists]);
  // las columnas de la solapa: las de la lista abierta; en "Todas", las de todas las listas unidas
  const columns = useMemo(() => (active ? stagesOf(active) : mergedStages(lists)), [active, lists]);
  const { collapsed, toggle } = useCollapsed(active ? String(active.id) : "all");
  const stagesByList = useMemo(() => new Map((lists ?? []).map((l) => [l.id, stagesOf(l)])), [lists]);
  // si la lista del prospecto tiene esa columna (en "Todas" se ven columnas de otras listas)
  const fits = useCallback((lead: Lead, key: ProspectStatus) =>
    (stagesByList.get(lead.list_id ?? -1) ?? STATUSES).some((s) => s.key === key), [stagesByList]);
  const columnOf = useMemo(() => {
    const keys = new Set(columns.map((c) => c.key));
    const entry = entryOf(columns).key;
    return (l: Lead) => (l.status && keys.has(l.status) ? l.status : entry); // un estado que ya no está: a la de entrada
  }, [columns]);
  const countByList = useMemo(() => {
    const c = new Map<number, number>();
    for (const l of leads ?? []) if (l.list_id != null) c.set(l.list_id, (c.get(l.list_id) ?? 0) + 1);
    return c;
  }, [leads]);
  // lo de la solapa abierta (en "Todas", todo)
  const inList = useMemo(() => (leads ?? []).filter((l) => !active || l.list_id === active.id), [leads, active]);

  const categories = useMemo(() => [...new Set(inList.map((l) => l.query_category))].sort((a, b) => a.localeCompare(b, "es")), [inList]);
  const shown = useMemo(() => {
    return inList.filter((l) => (!category || l.query_category === category)
      && (!quadrant || l.prospect_score?.quadrant === quadrant)
      && (!priority || (priority === "none" ? !l.priority : l.priority === priority))
      && (!tag || (l.tags ?? []).includes(tag))
      && (!followUps || !!l.follow_up)
      && matchesQuery(l, text))
      // en cada columna: primero tu prioridad (alta, media, baja), después los que piden seguimiento y al final el puntaje
      .sort((a, b) => priorityRank(a.priority) - priorityRank(b.priority)
        || Number(!!b.follow_up) - Number(!!a.follow_up)
        || (b.prospect_score?.priority ?? -1) - (a.prospect_score?.priority ?? -1));
  }, [inList, text, category, quadrant, priority, tag, followUps]);
  const tags = useMemo(() => allTags(leads ?? []), [leads]); // sugerencias de todas las listas
  const stageCounts = useMemo(() => {
    const c = new Map<string, number>();
    for (const l of inList) c.set(columnOf(l), (c.get(columnOf(l)) ?? 0) + 1);
    return c;
  }, [inList, columnOf]);
  const pending = useMemo(() => {
    const items = inList.filter((l) => l.follow_up);
    return { total: items.length, due: items.filter((l) => l.follow_up!.kind === "due").length };
  }, [inList]);
  const quadrantCounts = useMemo(() => {
    const c: Partial<Record<Quadrant, number>> = {};
    for (const l of inList) if (l.prospect_score?.quadrant) c[l.prospect_score.quadrant] = (c[l.prospect_score.quadrant] ?? 0) + 1;
    return c;
  }, [inList]);

  const replace = useCallback((lead: Lead) => setLeads((prev) => prev?.map((l) => (l.id === lead.id ? lead : l)) ?? prev), []);

  // mover de columna: se ve al instante y, si la API falla, vuelve a donde estaba
  const move = useCallback(async (id: string, status: ProspectStatus) => {
    const before = leads?.find((l) => l.id === id);
    if (!before || before.status === status) return;
    setLeads((prev) => prev?.map((l) => (l.id === id ? { ...l, status, status_updated_at: new Date().toISOString() } : l)) ?? prev);
    try {
      replace(await api.updateProspect(id, { status }));
      setError(null);
      notifyFollowUps();
    } catch (e) {
      replace(before);
      setError(`No se pudo mover "${before.name}": ${errorText(e)}`);
      throw e;
    }
  }, [leads, replace]);

  // quitar un prospecto borra su estado, historial y notas: se pide confirmar y se avisa que no se puede deshacer
  const remove = useCallback(async (lead: Lead) => {
    if (!window.confirm(removeWarning(lead))) return;
    try {
      await api.removeProspects([lead.id]);
      setLeads((prev) => prev?.filter((l) => l.id !== lead.id) ?? prev);
      setOpenId((id) => (id === lead.id ? null : id));
      setError(null);
      notifyFollowUps();
    } catch (e) {
      setError(`No se pudo quitar "${lead.name}": ${errorText(e)}`);
    }
  }, []);

  // lo agrega (o actualiza, si ya estaba) y abre su ficha para revisarlo en el momento
  const addProspect = useCallback((lead: Lead) => {
    setLeads((prev) => (prev?.some((l) => l.id === lead.id) ? prev.map((l) => (l.id === lead.id ? lead : l)) : [lead, ...(prev ?? [])]));
    setAddOpen(false);
    setOpenId(lead.id);
  }, []);

  const onDrop = (col: BoardStage) => (e: DragEvent) => {
    e.preventDefault();
    setDragOver(null);
    setDragging(null);
    const lead = leads?.find((l) => l.id === e.dataTransfer.getData("text/plain"));
    if (!lead) return;
    if (!fits(lead, col.key)) {
      setError(`«${lead.name}» está en la lista «${listNames.get(lead.list_id ?? -1) ?? "?"}», que no tiene la columna «${col.label}».`);
      return;
    }
    move(lead.id, col.key).catch(() => undefined);
  };

  const open = leads?.find((l) => l.id === openId) ?? null;

  return (
    <div className="page page-wide">
      <div className="page-header">
        <div>
          <h1>Mis prospectos</h1>
          <p>Seguí cada negocio que elegiste: arrastrá la tarjeta a otra columna a medida que avanza la conversación.</p>
        </div>
        <div className="row">
          <button className="btn btn-primary btn-sm" onClick={() => setAddOpen(true)}>Agregar prospecto</button>
          <a className="btn btn-ghost btn-sm" href={api.prospectsExportUrl("xlsx", active?.id)} download>Exportar a Excel</a>
          <a className="btn btn-ghost btn-sm" href={api.prospectsExportUrl("csv", active?.id)} download>CSV</a>
        </div>
      </div>

      {lists && (
        <div className="tabs prospect-tabs" role="tablist" aria-label="Listas de prospectos">
          <a role="tab" aria-selected={!active} className={`tab${!active ? " active" : ""}`} href="#/prospectos">
            Todas · {num(leads?.length ?? 0)}
          </a>
          {lists.map((l) => (
            <a key={l.id} role="tab" aria-selected={active?.id === l.id} className={`tab${active?.id === l.id ? " active" : ""}`}
              href={`#/prospectos/${l.id}`} title={l.description ?? undefined}>
              {l.name} · {num(countByList.get(l.id) ?? 0)}
            </a>
          ))}
          <button type="button" className="tab tab-add" onClick={() => setEditing("new")}>＋ Nueva lista</button>
        </div>
      )}
      {active && (
        <div className="list-head">
          <span className={`small ${active.description ? "muted" : "faint"}`}>{active.description ?? "Sin descripción."}</span>
          <button className="btn btn-ghost btn-sm" onClick={() => setTemplatesOpen(true)}
            title="Mensajes guardados de esta lista, para WhatsApp o mail">
            Mensajes{active.templates?.length ? ` · ${active.templates.length}` : ""}
          </button>
          <button className="btn btn-ghost btn-sm" onClick={() => setColumnsOpen(true)}
            title="Ordenar, renombrar, agregar o borrar las columnas de esta lista">Columnas</button>
          <button className="btn btn-ghost btn-sm" onClick={() => setEditing(active)}>Editar lista</button>
        </div>
      )}

      {error && <div style={{ marginBottom: 14 }}><Alert kind="error">{error}</Alert></div>}
      {pending.total > 0 && (
        <div className="followup-banner" role="status">
          <Alert kind="warning">
            <strong>{plural(pending.total, "prospecto pide", "prospectos piden")} seguimiento</strong>
            {": "}
            {[pending.due ? `${pending.due} para volver a contactar` : "", pending.total - pending.due ? `${pending.total - pending.due} sin novedades hace más de 48 h` : ""]
              .filter(Boolean).join(" y ")}.
            {" "}
            <button className="link-btn" onClick={() => setFollowUps(!followUps)}>{followUps ? "Ver todos" : "Ver solo esos"}</button>
          </Alert>
        </div>
      )}

      {leads == null ? <Spinner label="Cargando prospectos…" /> : leads.length === 0 ? (
        <div className="card empty">
          <p>Todavía no guardaste prospectos. Abrí una búsqueda, marcá los negocios que te interesan y tocá "Guardar en Mis prospectos", o agregá uno puntual con su link de Maps.</p>
          <div className="row" style={{ justifyContent: "center" }}>
            <button className="btn btn-primary" onClick={() => go("busquedas")}>Ver búsquedas</button>
            <button className="btn btn-ghost" onClick={() => setAddOpen(true)}>Agregar prospecto</button>
          </div>
        </div>
      ) : active && inList.length === 0 ? (
        <div className="card empty">
          <p>La lista «{active.name}» está vacía. Elegila al guardar negocios desde una búsqueda o el panel del sector, o agregá uno con su link de Maps.</p>
          <div className="row" style={{ justifyContent: "center" }}>
            <button className="btn btn-primary" onClick={() => setAddOpen(true)}>Agregar prospecto</button>
          </div>
        </div>
      ) : (
        <>
          <div className="filters">
            <input className="input" style={{ width: 260 }} placeholder="Buscar por nombre, teléfono (aunque sean 4 dígitos) o nota…" value={text}
              onChange={(e) => setText(e.target.value)} aria-label="Buscar prospectos" />
            {categories.length > 1 && (
              <select className="select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Rubro">
                <option value="">Todos los rubros</option>
                {categories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            )}
            <select className="select" value={priority} onChange={(e) => setPriority(e.target.value as Priority | "none" | "")} aria-label="Prioridad">
              <option value="">Todas las prioridades</option>
              {PRIORITY_ORDER.map((p) => <option key={p} value={p}>Prioridad {PRIORITIES[p].label.toLowerCase()}</option>)}
              <option value="none">Sin prioridad</option>
            </select>
            {tags.length > 0 && (
              <select className="select" value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Tag">
                <option value="">Todos los tags</option>
                {tags.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            )}
            {QUADRANT_ORDER.filter((k) => quadrantCounts[k]).map((k) => (
              <button key={k} className={`chip ${QUADRANTS[k].chip}${quadrant === k ? " selected" : ""}`} title={QUADRANTS[k].help}
                onClick={() => setQuadrant(quadrant === k ? null : k)}>
                {QUADRANTS[k].label} · {quadrantCounts[k]}
              </button>
            ))}
            <span className="spacer" />
            <span className="small muted">{num(shown.length)} de {num(inList.length)} prospectos</span>
          </div>

          <div className="kanban" style={{ gridTemplateColumns: columns.map((c) => (collapsed.has(c.key) ? "44px" : "minmax(150px, 1fr)")).join(" ") }}>
            {columns.map((col) => {
              const cards = shown.filter((l) => columnOf(l) === col.key);
              const folded = collapsed.has(col.key);
              const blocked = dragging != null && !fits(dragging, col.key); // la lista de esa tarjeta no tiene esta columna
              return (
                <section key={col.key} aria-label={col.label}
                  className={`kanban-col${folded ? " folded" : ""}${dragOver === col.key ? " drop" : ""}${blocked ? " blocked" : ""}`}
                  onDragOver={(e) => { if (blocked) return; e.preventDefault(); setDragOver(col.key); }}
                  onDragLeave={() => setDragOver((d) => (d === col.key ? null : d))}
                  onDrop={onDrop(col)}>
                  <header className="kanban-col-head" style={{ borderTopColor: col.color }} title={col.help ?? undefined}
                    onClick={folded ? () => toggle(col.key) : undefined}>
                    <button type="button" className="kanban-fold" aria-expanded={!folded}
                      aria-label={folded ? `Mostrar la columna ${col.label}` : `Colapsar la columna ${col.label}`}
                      title={folded ? "Mostrar" : "Colapsar (sigue recibiendo tarjetas)"}
                      onClick={(e) => { e.stopPropagation(); toggle(col.key); }}>{folded ? "›" : "‹"}</button>
                    <span className="kanban-col-title">{col.label}</span>
                    <span className="kanban-count">{cards.length}</span>
                  </header>
                  {!folded && (
                    <div className="kanban-cards">
                      {cards.map((l) => (
                        <Card key={l.id} lead={l} listName={!active && (lists?.length ?? 0) > 1 ? listNames.get(l.list_id ?? -1) : null}
                          onOpen={() => setOpenId(l.id)} onRemove={() => remove(l)}
                          onDragStart={(e) => { e.dataTransfer.setData("text/plain", l.id); e.dataTransfer.effectAllowed = "move"; setDragging(l); }}
                          onDragEnd={() => { setDragging(null); setDragOver(null); }} />
                      ))}
                      {cards.length === 0 && <span className="kanban-empty">Arrastrá acá</span>}
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        </>
      )}

      {open && (
        <ProspectDrawer lead={open} onClose={() => setOpenId(null)} onMove={move} onSaved={replace} tagSuggestions={tags}
          lists={lists ?? []}
          onRemoved={(id) => { setLeads((prev) => prev?.filter((l) => l.id !== id) ?? prev); setOpenId(null); }} />
      )}
      {addOpen && (
        <AddProspectDialog lists={lists ?? []} defaultListId={active?.id ?? null}
          onClose={() => setAddOpen(false)} onAdded={addProspect} />
      )}
      {editing && (
        <ListDialog list={editing === "new" ? undefined : editing} onClose={() => setEditing(null)}
          onSaved={(l) => { const created = editing === "new"; setEditing(null); if (created) go("prospectos", l.id); }}
          onDelete={editing !== "new" ? () => { setDeleting(editing); setEditing(null); } : undefined} />
      )}
      {templatesOpen && active && (
        <TemplatesDialog list={active} lists={lists ?? []} onClose={() => setTemplatesOpen(false)} />
      )}
      {columnsOpen && active && (
        <ColumnsDialog list={active} counts={stageCounts} onClose={() => setColumnsOpen(false)}
          onChanged={() => { reloadLeads(); notifyFollowUps(); }} />
      )}
      {deleting && (
        <DeleteListDialog list={deleting} lists={lists ?? []} count={countByList.get(deleting.id) ?? 0}
          onClose={() => setDeleting(null)}
          onDeleted={(r) => { setDeleting(null); reloadLeads(); notifyFollowUps(); go("prospectos", r.moveTo); }} />
      )}
    </div>
  );
}
