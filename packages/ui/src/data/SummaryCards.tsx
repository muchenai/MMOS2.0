import type { ReactNode } from "react";
import { formatSummaryAmount } from "./summaryAmount";

export type SummaryTone = "purple" | "blue" | "amber" | "green" | "red";
/** Value meaning, not decoration: income green, expense red, overdue or attention orange. */
export type SummaryStatus = "positive" | "negative" | "warning";

export interface SummaryCard {
  label: string;
  /** Counts are numbers; money stays the exact decimal string the API returned. */
  value: number | string | null | undefined;
  /** Amount cards group digits and are announced by their label, count cards as "<label>数量". */
  kind?: "count" | "amount";
  /** Shown after a present value, e.g. "元" or "个". */
  unit?: string;
  icon?: ReactNode;
  /** Icon colour. */
  tone?: SummaryTone;
  status?: SummaryStatus;
  /** One short line under the value, such as the overdue part of a receivable. */
  hint?: ReactNode;
  hintStatus?: SummaryStatus;
  /** Shown instead of the value when it is withheld, e.g. "无权限"; missing data shows "—". */
  unavailable?: string;
  /** Makes the card a button, usually applying the matching list filter. */
  onClick?: () => void;
  /** Distinguishes cards that share a label. */
  key?: string;
}

function SummaryCardItem({ label, value, kind = "count", unit, icon, tone = "purple", status, hint, hintStatus, unavailable, onClick }: SummaryCard) {
  const present = value != null;
  const shown = !present ? unavailable ?? "—" : kind === "amount" ? formatSummaryAmount(value) : String(value);
  const className = [
    "commercial-stat",
    icon && "commercial-stat-with-icon",
    kind === "amount" && "commercial-stat-amount",
    status && `commercial-stat-${status}`,
    onClick && "commercial-stat-action",
  ].filter(Boolean).join(" ");
  // Only phrasing content, so the same markup is valid inside a button.
  const content = <>
    {icon && <span className={`commercial-stat-icon commercial-stat-icon-${tone}`} aria-hidden="true">{icon}</span>}
    <span className="commercial-stat-content">
      <span className="commercial-stat-label">{label}</span>
      <strong aria-label={kind === "count" ? `${label}数量` : label}>
        {shown}{present && unit && <span className="commercial-stat-unit">{unit}</span>}
      </strong>
      {hint != null && hint !== false && <span className={`commercial-stat-hint${hintStatus ? ` commercial-stat-hint-${hintStatus}` : ""}`}>{hint}</span>}
    </span>
  </>;
  // The inner label and value label would otherwise name the button twice without its value.
  return onClick
    ? <button type="button" className={className} onClick={onClick} aria-label={`${label} ${shown}${present && unit ? unit : ""}`}>{content}</button>
    : <div className={className}>{content}</div>;
}

export function SummaryCards({ items }: { items: SummaryCard[] }) {
  if (!items.length) return null;
  return <div className="commercial-stats">
    {items.map(({ key, ...item }) => <SummaryCardItem key={key ?? item.label} {...item} />)}
  </div>;
}
