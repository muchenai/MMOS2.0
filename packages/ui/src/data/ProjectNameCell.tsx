import { useEffect, useRef, useState, type ReactNode } from "react";
import { Tooltip } from "antd";
import { copyNameText } from "./copyNameText";

function NameCopy({ name, label }: { name: string; label: string }) {
  const [status, setStatus] = useState<"idle" | "copied" | "error">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const busy = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; clearTimeout(timer.current); };
  }, []);
  const hint = status === "copied" ? "已复制" : status === "error" ? "复制失败，请选中名称手动复制" : `复制${label}`;
  return <>
    <Tooltip title={hint} trigger={["hover", "focus"]}>
      <button type="button" className="commercial-project-copy" aria-label={`复制${label}`} onClick={async event => {
        event.stopPropagation();
        if (busy.current) return;
        busy.current = true;
        clearTimeout(timer.current);
        const copied = await copyNameText(name);
        busy.current = false;
        if (!mounted.current) return;
        setStatus(copied ? "copied" : "error");
        if (copied) timer.current = setTimeout(() => setStatus("idle"), 2000);
      }}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          {status === "copied" ? <path d="m5 12 4 4L19 6" /> : status === "error" ? <><circle cx="12" cy="12" r="9" /><path d="M12 7v6m0 4h.01" /></> : <><rect x="8" y="8" width="12" height="13" rx="2" /><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" /></>}
        </svg>
      </button>
    </Tooltip>
    <span role="status" className="commercial-project-copy-status">{status === "idle" ? "" : hint}</span>
  </>;
}

/** Shared project identity presentation; routing remains owned by the caller. */
export function ProjectNameCell({ name, subtitle, icon, onClick, nameLabel = "项目名称" }: {
  name: string;
  subtitle?: string;
  icon?: ReactNode;
  onClick?: () => void;
  nameLabel?: "项目名称" | "需求名称";
}) {
  const copyable = Boolean(name.trim()) && !["—", "--", "-"].includes(name.trim());
  const identity = <>
    {icon && <span className="commercial-project-icon" aria-hidden="true">{icon}</span>}
    <span className="commercial-project-text"><strong>{name}</strong>{subtitle && <small>{subtitle}</small>}</span>
  </>;
  return <div className="commercial-project-name" onKeyDown={event => event.stopPropagation()}>
    <Tooltip title={<span className="commercial-project-full-name">{name}</span>} trigger={["hover", "focus"]}>
      {onClick
        ? <button type="button" className="commercial-project-link" aria-label={name} onClick={event => { event.stopPropagation(); onClick(); }}>{identity}</button>
        : <span className="commercial-project-link commercial-project-static" tabIndex={0}>{identity}</span>}
    </Tooltip>
    {copyable && <NameCopy key={name} name={name} label={nameLabel} />}
  </div>;
}
