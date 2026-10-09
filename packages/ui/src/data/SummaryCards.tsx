import type { ReactNode } from "react";

export interface SummaryCard {
  label: string;
  value: number | undefined;
  icon?: ReactNode;
  tone?: "purple" | "blue" | "amber" | "green" | "red";
}

export function SummaryCards({ items }: { items: SummaryCard[] }) {
  if (!items.length) return null;
  return <div className="commercial-stats">
    {items.map(({ label, value, icon, tone = "purple" }) => (
      <div className={`commercial-stat${icon ? " commercial-stat-with-icon" : ""}`} key={label}>
        {icon && <div className={`commercial-stat-icon commercial-stat-icon-${tone}`} aria-hidden="true">{icon}</div>}
        <div className="commercial-stat-content">
          <span>{label}</span>
          <strong aria-label={`${label}数量`}>{value ?? "—"}</strong>
        </div>
      </div>
    ))}
  </div>;
}
