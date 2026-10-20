import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

export function Card({ title, subtitle, actions, children, className = "" }: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-header">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p>{subtitle}</p>}
          </div>
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, accent = false }: { label: string; value: ReactNode; hint?: ReactNode; accent?: boolean }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className={`stat-value${accent ? " accent" : ""}`}>{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function Alert({ kind = "info", children }: { kind?: "info" | "warning" | "error"; children: ReactNode }) {
  return <div className={`alert ${kind}`} role={kind === "error" ? "alert" : "status"}>{children}</div>;
}

export function Progress({ value, label }: { value: number | null; label: string }) {
  const width = value == null ? undefined : `${Math.min(100, Math.max(0, value * 100))}%`;
  return (
    <div className={`progress${value == null ? " indeterminate" : ""}`} role="progressbar" aria-label={label}
      aria-valuenow={value == null ? undefined : Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div style={width ? { width } : undefined} />
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="row muted">
      <span className="spinner" aria-hidden />
      {label}
    </span>
  );
}

// Nombre con un lápiz al lado para ponerlo a mano (Enter guarda, Escape cancela, vacío vuelve al texto de base).
// `children` es cómo se muestra cuando no se está editando (por defecto, `value` como texto plano); se puede pasar
// un link para que siga siendo navegable además de editable.
export function EditableLabel({ value, placeholder, onSave, children, "aria-label": ariaLabel }: {
  value: string;              // lo que se muestra cuando no hay nombre puesto (ej. la zona), y lo que se edita
  placeholder: string;
  onSave: (label: string) => Promise<void>;
  children?: ReactNode;
  "aria-label": string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) { setDraft(value); inputRef.current?.focus(); inputRef.current?.select(); }
  }, [editing]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    if (draft.trim() === value.trim()) return setEditing(false);
    setSaving(true);
    try {
      await onSave(draft.trim());
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") save();
    else if (e.key === "Escape") setEditing(false);
  }

  if (editing) {
    return (
      // sin esto, un clic adentro del campo (para mover el cursor) burbujea y dispara el onClick de la fila
      // que lo contiene (por ejemplo, navegar a la búsqueda), cerrando la edición antes de tiempo
      <span className="editable-label editing" onClick={(e) => e.stopPropagation()}>
        <input ref={inputRef} className="input input-inline" value={draft} placeholder={placeholder} disabled={saving}
          aria-label={ariaLabel} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKey} onBlur={save} />
      </span>
    );
  }
  return (
    <span className="editable-label">
      {children ?? value}
      <button type="button" className="editable-label-edit" onClick={(e) => { e.stopPropagation(); setEditing(true); }}
        title="Ponerle un nombre" aria-label={`${ariaLabel}: ponerle un nombre`}>
        <svg viewBox="0 0 24 24" aria-hidden><path d="M16.5 3.5 20.5 7.5 8 20 3.5 20.5 4 16Z" /></svg>
      </button>
    </span>
  );
}

export function Bar({ value, severe = false }: { value: number | null; severe?: boolean }) {
  return (
    <div className="bar-track">
      <div className={`bar-fill${severe ? " severe" : ""}`} style={{ width: `${Math.min(100, (value ?? 0) * 100)}%` }} />
    </div>
  );
}
