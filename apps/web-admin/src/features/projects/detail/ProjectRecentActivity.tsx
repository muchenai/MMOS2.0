import { useEffect, useRef, useState } from "react";
import { Button, Empty } from "antd";
import { useProjectHistory } from "../useProjectHistory";
import { ResourceState } from "../ResourceState";
import { EnumTag } from "../../../shared/presentation/EnumTag";
import { formatDateTime } from "../../../shared/presentation/dateTime";
import { personName } from "../../../shared/presentation/personName";

function Activity({ projectId, onDenied }: { projectId: number; onDenied: (error: Error) => void }) {
  const state = useProjectHistory(projectId, onDenied);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const statuses = [...state.data.statuses].sort((a, b) => b.changed_at.localeCompare(a.changed_at)).slice(0, 5);
  if (!statuses.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无状态变更记录" />;
  return <ol className="pd-activity">{statuses.map(row => <li key={row.history_id}>
    <div><EnumTag domain="project" value={row.to_status} /><time>{formatDateTime(row.changed_at)}</time><span>{personName(row.changed_by_name)}</span></div>
    <p>{row.reason || "未填写原因"}</p>
  </li>)}</ol>;
}

/** Keep the first paint independent of the full history endpoint. */
export function ProjectRecentActivity({ projectId, onDenied, navigate }: { projectId: number; onDenied: (error: Error) => void; navigate: (path: string) => void }) {
  const [visible, setVisible] = useState(false);
  const anchor = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!anchor.current || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { setVisible(true); observer.disconnect(); }
    });
    observer.observe(anchor.current);
    return () => observer.disconnect();
  }, []);
  return <section className="pd-section" ref={anchor} aria-label="项目状态变更">
    <header className="pd-section-heading"><div><small>最近动态</small><h2>项目状态变更</h2></div><Button type="link" onClick={() => navigate(`/projects/${projectId}/history`)}>查看全部记录</Button></header>
    {visible ? <Activity projectId={projectId} onDenied={onDenied} /> : <Button onClick={() => setVisible(true)}>加载最近动态</Button>}
  </section>;
}
