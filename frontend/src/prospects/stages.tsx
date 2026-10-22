import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type ProspectList, type BoardStage } from "../api";
import { plural } from "../format";
import { notifyLists, useEscape } from "./lists";
import { entryOf, MAX_STAGES, STAGE_COLORS, stagesOf } from "./statuses";

// Columnas del tablero: cada lista tiene las suyas. Acá se ordenan, renombran, pintan, agregan y borran (eso se
// guarda en la base); colapsarlas es de cada navegador (localStorage), porque depende de la pantalla que usás.

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

const COLLAPSED = "lpr.kanban.collapsed"; // {"<id de lista>" | "all": [clave de columna, ...]}

function readCollapsed(): Record<string, string[]> {
  try {
    const value = JSON.parse(localStorage.getItem(COLLAPSED) ?? "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

/** Las columnas colapsadas de una solapa (`scope`: el id de la lista, o "all" para "Todas"). */
export function useCollapsed(scope: string) {
  const [all, setAll] = useState(readCollapsed);
  const collapsed = useMemo(() => new Set(all[scope] ?? []), [all, scope]);
  const toggle = useCallback((key: string) => {
    setAll((prev) => {
      const current = new Set(prev[scope] ?? []);
      if (current.has(key)) current.delete(key);
      else current.add(key);
      const next = { ...prev, [scope]: [...current] };
      try { localStorage.setItem(COLLAPSED, JSON.stringify(next)); } catch { /* sin almacenamiento */ }
      return next;
    });
  }, [scope]);
  return { collapsed, toggle };
}

// --------------------------------------------------------------------------- una columna en el panel

function StageRow({ stage, index, total, count, busy, others, onRename, onColor, onOpen, onMove, onDelete }: {
  stage: BoardStage;
  index: number;
  total: number;
  count: number;
  busy: boolean;
  others: BoardStage[];                                   // a dónde pueden pasar sus prospectos si se la borra
  onRename: (label: string) => Promise<boolean>;
  onColor: (color: string) => void;
  onOpen: (open: boolean) => void;
  onMove: (delta: -1 | 1) => void;
  onDelete: (moveTo: number | null) => Promise<boolean>;
}) {
  const [label, setLabel] = useState(stage.label);
  useEffect(() => setLabel(stage.label), [stage.label]);
  const [palette, setPalette] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [moveTo, setMoveTo] = useState<number | null>(null);

  async function rename() {
    const value = label.trim();
    if (!value || value === stage.label) return setLabel(stage.label);
    if (!(await onRename(value))) setLabel(stage.label);
  }

  function askDelete() {
    setMoveTo((others.find((s) => s.entry) ?? others[0])?.id ?? null);
    setConfirming(true);
  }

  return (
    <li className="stage-row" aria-label={`Columna ${stage.label}`}>
      <div className="stage-line">
        <span className="stage-arrows">
          <button type="button" className="btn btn-ghost btn-xs" disabled={busy || index === 0} onClick={() => onMove(-1)}
            aria-label={`Subir ${stage.label}`} title="Más a la izquierda">↑</button>
          <button type="button" className="btn btn-ghost btn-xs" disabled={busy || index === total - 1} onClick={() => onMove(1)}
            aria-label={`Bajar ${stage.label}`} title="Más a la derecha">↓</button>
        </span>
        <button type="button" className="stage-color" style={{ background: stage.color }} disabled={busy}
          onClick={() => setPalette(!palette)} aria-label={`Color de ${stage.label}`} aria-expanded={palette} />
        <input className="input input-sm stage-label" value={label} maxLength={30} disabled={busy}
          aria-label={`Nombre de la columna ${stage.label}`}
          onChange={(e) => setLabel(e.target.value)} onBlur={rename}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") { e.stopPropagation(); setLabel(stage.label); } }} />
        <select className="select select-sm" value={stage.open ? "open" : "closed"} disabled={busy}
          aria-label={`Tipo de la columna ${stage.label}`} onChange={(e) => onOpen(e.target.value === "open")}>
          <option value="open">Abierta</option>
          <option value="closed">Cerrada</option>
        </select>
        <span className="small faint stage-count" title="Prospectos en esta columna">{count}</span>
        <span className="stage-end">{stage.entry ? (
          <span className="chip stage-entry" title="Acá caen los prospectos nuevos. Se puede renombrar y mover, pero no borrar.">Entrada</span>
        ) : (
          <button type="button" className="btn btn-ghost btn-xs stage-delete" disabled={busy || confirming} onClick={askDelete}
            aria-label={`Borrar la columna ${stage.label}`} title="Borrar columna">✕</button>
        )}</span>
      </div>
      {palette && (
        <div className="stage-palette" role="group" aria-label={`Colores para ${stage.label}`}>
          {STAGE_COLORS.map((c) => (
            <button key={c} type="button" className={`stage-swatch${c === stage.color ? " selected" : ""}`} style={{ background: c }}
              aria-label={`Color ${c}`} onClick={() => { setPalette(false); if (c !== stage.color) onColor(c); }} />
          ))}
        </div>
      )}
      {confirming && (
        <div className="stage-confirm" role="group" aria-label={`Borrar ${stage.label}`}>
          {count > 0 ? (
            <span className="small">
              Tiene {plural(count, "prospecto", "prospectos")}. Pasan a{" "}
              <select className="select select-sm" aria-label="Columna de destino" value={moveTo ?? ""} onChange={(e) => setMoveTo(Number(e.target.value))}>
                {others.map((s) => <option key={s.id} value={s.id!}>{s.label}</option>)}
              </select>
              <span className="faint"> (queda en el historial de cada uno)</span>
            </span>
          ) : (
            <span className="small">Está vacía.</span>
          )}
          <span className="row" style={{ gap: 6 }}>
            <button type="button" className="btn btn-danger btn-xs" disabled={busy}
              onClick={async () => { if (await onDelete(count > 0 ? moveTo : null)) setConfirming(false); }}>Borrar columna</button>
            <button type="button" className="btn btn-ghost btn-xs" disabled={busy} onClick={() => setConfirming(false)}>Cancelar</button>
          </span>
        </div>
      )}
    </li>
  );
}

// --------------------------------------------------------------------------- el panel

export function ColumnsDialog({ list, counts, onClose, onChanged }: {
  list: ProspectList;
  counts: Map<string, number>;              // cuántos prospectos de la lista hay ahora en cada columna
  onClose: () => void;
  onChanged: () => void;                    // cambió algo: recargar el tablero y los avisos
}) {
  const [stages, setStages] = useState<BoardStage[]>(() => stagesOf(list));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newLabel, setNewLabel] = useState("");
  const [newOpen, setNewOpen] = useState(true);
  useEscape(onClose, busy);
  const editable = stages.every((s) => s.id != null); // una API vieja manda la lista sin sus columnas

  async function run(action: () => Promise<ProspectList | null>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      const updated = await action();
      if (updated) setStages(stagesOf(updated));
      notifyLists();
      onChanged();
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const update = (s: BoardStage, body: { label?: string; color?: string; open?: boolean }) =>
    run(() => api.updateStage(list.id, s.id!, body));

  function move(index: number, delta: -1 | 1) {
    const ids = stages.map((s) => s.id!);
    [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]];
    run(() => api.reorderStages(list.id, ids));
  }

  const remove = (s: BoardStage, moveTo: number | null) => run(async () => {
    await api.deleteStage(list.id, s.id!, moveTo);
    setStages((prev) => prev.filter((x) => x.id !== s.id));
    return null;
  });

  async function add() {
    const label = newLabel.trim();
    if (!label || busy) return;
    if (await run(() => api.createStage(list.id, { label, open: newOpen }))) setNewLabel("");
  }

  const entry = entryOf(stages);
  return (
    <>
      <div className="overlay modal-overlay" onClick={() => !busy && onClose()} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={`Columnas de ${list.name}`}>
        <div className="modal-header">
          <div className="stack" style={{ gap: 2 }}>
            <h2>Columnas de «{list.name}»</h2>
            <span className="small muted">Cada lista tiene las suyas. Los cambios se guardan al momento.</span>
          </div>
          <span className="spacer" />
          <button className="btn btn-ghost" onClick={onClose} disabled={busy} aria-label="Cerrar">✕</button>
        </div>
        <div className="modal-body">
          {!editable ? (
            <p className="small">La API que está corriendo es de una versión anterior: reiniciala para poder configurar las columnas.</p>
          ) : (
            <>
              <ol className="stage-list" aria-label="Columnas de la lista">
                {stages.map((s, i) => (
                  <StageRow key={s.id} stage={s} index={i} total={stages.length} count={counts.get(s.key) ?? 0} busy={busy}
                    others={stages.filter((x) => x.id !== s.id)}
                    onRename={(label) => update(s, { label })} onColor={(color) => update(s, { color })}
                    onOpen={(open) => update(s, { open })} onMove={(delta) => move(i, delta)}
                    onDelete={(moveTo) => remove(s, moveTo)} />
                ))}
              </ol>
              {error && <span className="field-error" role="alert">{error}</span>}
              {stages.length < MAX_STAGES ? (
                <div className="row stage-add">
                  <input className="input input-sm" placeholder="Nombre de la columna nueva" maxLength={30} value={newLabel} disabled={busy}
                    aria-label="Nombre de la columna nueva" onChange={(e) => setNewLabel(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && add()} />
                  <select className="select select-sm" value={newOpen ? "open" : "closed"} disabled={busy}
                    aria-label="Tipo de la columna nueva" onChange={(e) => setNewOpen(e.target.value === "open")}>
                    <option value="open">Abierta</option>
                    <option value="closed">Cerrada</option>
                  </select>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={!newLabel.trim() || busy} onClick={add}>＋ Agregar columna</button>
                </div>
              ) : (
                <span className="small faint">Llegaste al máximo de {MAX_STAGES} columnas.</span>
              )}
              <ul className="small muted stage-legend">
                <li><strong>Abierta</strong>: sus prospectos siguen en curso y piden seguimiento (el aviso de 48 h). <strong>Cerrada</strong>: ya hay una decisión, no avisa.</li>
                <li><strong>Entrada</strong> («{entry.label}»): ahí caen los prospectos nuevos. Se puede renombrar y mover, pero no borrar.</li>
                <li>Renombrar o mover una columna no cambia a nadie de lugar. Para ocultar una que no usás, colapsala desde el tablero (‹).</li>
              </ul>
            </>
          )}
        </div>
      </div>
    </>
  );
}
