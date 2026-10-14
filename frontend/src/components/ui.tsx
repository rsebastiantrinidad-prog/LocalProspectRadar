import type { ReactNode } from "react";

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

export function Bar({ value, severe = false }: { value: number | null; severe?: boolean }) {
  return (
    <div className="bar-track">
      <div className={`bar-fill${severe ? " severe" : ""}`} style={{ width: `${Math.min(100, (value ?? 0) * 100)}%` }} />
    </div>
  );
}
