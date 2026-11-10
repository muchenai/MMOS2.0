import { useEffect, useRef, useState, type ReactNode } from "react";
import { CheckOutlined, CopyOutlined, ExclamationCircleOutlined } from "@ant-design/icons";
import { Tooltip, Typography } from "antd";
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
  return <Typography.Text className="commercial-project-copy-wrapper">
    <Tooltip title={hint} trigger={["hover", "focus"]}>
      <button type="button" className={`ant-typography-copy ant-typography-copy-icon-only commercial-project-copy${status === "copied" ? " ant-typography-copy-success" : status === "error" ? " commercial-project-copy-error" : ""}`} aria-label={`复制${label}`} onClick={async event => {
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
        {status === "copied" ? <CheckOutlined aria-hidden /> : status === "error" ? <ExclamationCircleOutlined aria-hidden /> : <CopyOutlined aria-hidden />}
      </button>
    </Tooltip>
    <span role="status" className="commercial-project-copy-status">{status === "idle" ? "" : hint}</span>
  </Typography.Text>;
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
