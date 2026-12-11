import type { CSSProperties, ReactNode } from "react";
import { Tooltip } from "antd";

export type ClampedCellTextProps = {
  /** Plain text value; ignored when `children` is provided. */
  text?: string | number | null;
  /** Rich content to render inside the clamped container (for example, a compact list). */
  children?: ReactNode;
  /** Custom tooltip content; defaults to `children ?? text`. Pass `false` to disable tooltip. */
  tooltip?: ReactNode | false;
  /** Maximum visible lines before ellipsis truncation. Defaults to 2. */
  lines?: number;
  /** Fallback text when `text` is empty and no `children` is provided. Defaults to "—". */
  emptyText?: string;
  /** Apply Ant Design secondary text tone. */
  secondary?: boolean;
  /** Maximum width of the hover tooltip in pixels. Defaults to 420. */
  maxWidth?: number;
  className?: string;
};

/** Multi-line clamped table cell text with scrollable full-content hover preview. */
export function ClampedCellText({
  text,
  children,
  tooltip,
  lines = 2,
  emptyText = "—",
  secondary = false,
  maxWidth = 420,
  className,
}: ClampedCellTextProps) {
  const hasChildren = children !== undefined && children !== null;
  if (!hasChildren) {
    const raw = text === null || text === undefined ? "" : String(text);
    const trimmed = raw.trim();
    if (!trimmed || trimmed === emptyText || trimmed === "—") {
      return (
        <span className={secondary ? "ant-typography-secondary" : undefined}>
          {emptyText}
        </span>
      );
    }
  }

  const content = hasChildren ? children : String(text);
  const tooltipContent = tooltip === false ? null : (tooltip ?? content);
  const clampStyle = lines !== 2 ? ({ "--erp-clamp-lines": lines } as CSSProperties) : undefined;
  const classes = [
    "erp-clamped-cell-text",
    secondary ? "ant-typography-secondary" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  const body = (
    <div className={classes} style={clampStyle}>
      {content}
    </div>
  );

  if (!tooltipContent) return body;

  return (
    <Tooltip
      styles={{ root: { maxWidth } }}
      title={<div className="erp-clamped-cell-tooltip">{tooltipContent}</div>}
    >
      {body}
    </Tooltip>
  );
}
