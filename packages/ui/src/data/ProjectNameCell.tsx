import { useId, useRef, useState, type ReactNode } from "react";
import { Popover, Tooltip, Typography } from "antd";

/** Shared project identity presentation; routing remains owned by the caller. */
export function ProjectNameCell({ name, subtitle, icon, onClick }: {
  name: string;
  subtitle?: string;
  icon?: ReactNode;
  onClick?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const expandButton = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const close = () => {
    setExpanded(false);
    expandButton.current?.focus();
  };
  const identity = <>
    {icon && <span className="commercial-project-icon" aria-hidden="true">{icon}</span>}
    <span className="commercial-project-text"><strong>{name}</strong>{subtitle && <small>{subtitle}</small>}</span>
  </>;
  return <div className="commercial-project-name" onKeyDown={(event) => {
    event.stopPropagation();
    if (event.key === "Escape" && expanded) {
      event.preventDefault();
      close();
    }
  }}>
    <Tooltip title={<span className="commercial-project-full-name">{name}</span>} trigger={["hover", "focus"]}>
      {onClick
        ? <button type="button" className="commercial-project-link" aria-label={name} onClick={(event) => { event.stopPropagation(); onClick(); }}>{identity}</button>
        : <span className="commercial-project-link commercial-project-static" tabIndex={0}>{identity}</span>}
    </Tooltip>
    <Popover trigger="click" open={expanded} onOpenChange={setExpanded} destroyOnHidden fresh content={
      <section hidden={!expanded} id={panelId} role="region" aria-label="项目全名" className="commercial-project-full-panel" onClick={(event) => event.stopPropagation()}>
        <Typography.Paragraph className="commercial-project-full-name" copyable={{ text: name, tooltips: ["复制项目全名", "已复制"] }}>{name}</Typography.Paragraph>
        <button type="button" onClick={close}>关闭全文</button>
      </section>
    }>
      <button ref={expandButton} type="button" className="commercial-project-expand" aria-label="查看项目全名" aria-expanded={expanded} aria-controls={expanded ? panelId : undefined} onClick={(event) => event.stopPropagation()}>全文</button>
    </Popover>
  </div>;
}
