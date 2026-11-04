import { useCallback, useId, useRef, useState, type ReactNode } from "react";
import { Button, Popover } from "antd";

/** Compact, accessible entry to an explanation and its optional action. */
export function ContextHint({ label, title = label, icon, count, tone = "info", description, action, accessibleLabel }: {
  label: string;
  title?: string;
  icon: ReactNode;
  count?: number;
  tone?: "info" | "warning";
  description: ReactNode;
  action?: { label: string; onClick: () => void };
  accessibleLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const keyboardOpen = useRef(false);
  const id = useId();
  const attachPanel = useCallback((node: HTMLDivElement | null) => {
    panel.current = node;
    if (node && keyboardOpen.current) {
      keyboardOpen.current = false;
      node.focus({ preventScroll: true });
    }
  }, []);
  const close = () => { setOpen(false); button.current?.focus({ preventScroll: true }); };
  return <Popover
    open={open} onOpenChange={setOpen} trigger={["hover", "click"]}
    placement="bottomLeft" mouseEnterDelay={0.2} mouseLeaveDelay={0.15} destroyOnHidden
    content={<div id={id} ref={attachPanel} className="mmos-context-hint-panel" role="dialog" aria-label={title} tabIndex={-1}
      onKeyDown={event => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); } }}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget) && !button.current?.contains(event.relatedTarget)) setOpen(false);
      }}>
      <strong className="mmos-context-hint-title">{title}</strong>
      <div className="mmos-context-hint-description">{description}</div>
      {action && <Button type="link" size="small" className="mmos-context-hint-action" onClick={() => { setOpen(false); action.onClick(); }}>{action.label}</Button>}
    </div>}
  >
    <button ref={button} type="button" className="mmos-context-hint" data-tone={tone}
      aria-label={accessibleLabel ?? `${label}${count === undefined ? "" : ` ${count} 个项目`}`}
      aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined}
      onKeyDown={event => {
        if (event.key === "Escape") { event.preventDefault(); setOpen(false); }
        if (["Enter", " ", "ArrowDown"].includes(event.key)) {
          event.preventDefault();
          if (open) { panel.current?.focus(); return; }
          keyboardOpen.current = true;
          setOpen(true);
        }
      }}>
      <span className="mmos-context-hint-icon" aria-hidden>{icon}</span>
      <span>{label}</span>
      {count !== undefined && <span className="mmos-context-hint-count" aria-hidden>{count}</span>}
    </button>
  </Popover>;
}
