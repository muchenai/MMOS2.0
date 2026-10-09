import type { ReactNode } from "react";

/** Shared project identity presentation; routing remains owned by the caller. */
export function ProjectNameCell({ name, subtitle, icon, onClick }: {
  name: string;
  subtitle?: string;
  icon: ReactNode;
  onClick: () => void;
}) {
  return <button type="button" className="commercial-project-link" aria-label={name} onClick={onClick}>
    <span className="commercial-project-icon" aria-hidden="true">{icon}</span>
    <span className="commercial-project-text"><strong>{name}</strong>{subtitle && <small>{subtitle}</small>}</span>
  </button>;
}
