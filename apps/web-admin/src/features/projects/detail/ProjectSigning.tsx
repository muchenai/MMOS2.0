import { FilePreviewLink } from "../../../shared/files/FilePreviewLink";
import { useCallback, useState } from "react";
import { Button, Table, Typography } from "antd";
import { ValueTag } from "@mmos/ui";
import { ApiError, type Schema } from "../api";
import { formatDateTime } from "../../../shared/presentation/dateTime";
import { useResource } from "../useResource";
import { ResourceState } from "../ResourceState";
import { signingApi } from "../signingApi";
import { ProjectSigningEditor } from "./ProjectSigningEditor";
import { refreshTodos } from "../../todos/api";

type Summary = Schema["ProjectSigningSummary"];
const labels: Record<Summary["state"], string> = { CONFIRMED: "已签单", PENDING: "待签单", HISTORICAL: "历史待核对", NOT_REQUIRED: "无需签单" };

export function ProjectSigningStatus({ summary }: { summary: Pick<Summary, "state"> }) {
  return <ValueTag label={labels[summary.state]} tone={summary.state === "CONFIRMED" ? "success" : summary.state === "PENDING" ? "attention" : "neutral"} />;
}

export function ProjectSigningCell({ projectId, summary, navigate }: {
  projectId: number; summary: Summary | null | undefined; navigate: (path: string) => void;
}) {
  if (!summary) return <>—</>;
  if (!summary.required) return <ProjectSigningStatus summary={summary} />;
  return <Button type="link" className="project-signing-cell" aria-label="查看签单情况" onClick={() => navigate(`/projects/${projectId}/signing`)}>
    <ProjectSigningStatus summary={summary} />
  </Button>;
}

type Props = { projectId: number; summary: Summary | null | undefined; navigate: (path: string) => void; onDenied: (e: Error) => void; onChanged: () => void; canManage?: boolean; memberOnly?: boolean };
export function ProjectSigningDetails(props: Props) {
  if (!props.summary) return <p className="pd-empty">暂无签单查看权限，签单资料不可见。</p>;
  if (!props.summary.required) return props.memberOnly ? <ProjectSigningStatus summary={props.summary} /> : null;
  return <SigningResource {...props} />;
}
function SigningResource({ projectId, navigate, onDenied, onChanged, canManage = true, memberOnly }: Props) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try { return await signingApi.detail(projectId, signal); }
    catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error);
      throw error;
    }
  }, [projectId, onDenied]), { refreshOnPermissionsChanged: true });
  const deny = (error: Error) => { state.deny(error); onDenied(error); };
  if (memberOnly && state.data) return <section className="pd-signing-panel" aria-label="签单资料">
    <ProjectSigningStatus summary={state.data} />
    <SigningFields signing={state.data} memberOnly />
  </section>;
  return state.data ? <SigningContent key={`${projectId}:${state.data.version}`} signing={state.data} canManage={canManage} navigate={navigate} onDenied={deny} onSaved={() => { refreshTodos(); state.reload(); onChanged(); }} /> : <ResourceState error={state.error} reload={state.reload} />;
}
function SigningContent({ signing, canManage, navigate, onDenied, onSaved }: {
  signing: Schema["ProjectSigningOut"]; canManage: boolean; navigate: (path: string) => void; onDenied: (e: Error) => void; onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const mayManage = canManage && signing.can_manage;
  return <section className="pd-signing-panel" aria-label="签单资料">
    <header className="pd-signing-header">
      <div className="pd-signing-heading">
        <h3>签单资料 <ProjectSigningStatus summary={signing} /></h3>
        {signing.state === "PENDING" && <span>由 PMO 在立项后补录</span>}
      </div>
      {mayManage && <Button onClick={() => setEditing(true)}>{signing.state === "CONFIRMED" ? "修改签单" : "填写签单"}</Button>}
    </header>
    <SigningFields signing={signing} />
    {(signing.updated_by_name || signing.updated_at) && <p className="pd-signing-maintainer">
      最近维护 <span>{[signing.updated_by_name, signing.updated_at && formatDateTime(signing.updated_at)].filter(Boolean).join(" · ")}</span>
    </p>}
    <section aria-label="签单修改记录" className="pd-signing-history">
      {signing.history.length ? <details>
        <summary>签单修改记录 <span>{signing.history.length} 条</span></summary>
        <Table<Schema["ProjectSigningHistoryOut"]> rowKey="id" size="small" dataSource={signing.history} pagination={false} scroll={{ x: 620 }}
          expandable={{ expandedRowRender: row => <div className="pd-signing-comparison">
            {row.before && <section><h4>修改前</h4><SigningFields signing={row.before} /></section>}
            <section><h4>修改后</h4><SigningFields signing={row.after} /></section>
          </div> }}
          columns={[
            { title: "操作时间", dataIndex: "recorded_at", render: formatDateTime, width: 160 },
            { title: "动作", dataIndex: "action", render: (value: string) => ({ CONFIRMED: "确认签单", UPDATED: "修改签单", MIGRATED: "历史迁入" })[value] || value, width: 100 },
            { title: "操作人", dataIndex: "actor_name", width: 100 },
            { title: "原因", dataIndex: "reason", render: (value: string) => value || "—" },
            { title: "来源", render: (_, row) => signing.can_view_quotation && row.source_quote_id ? <Button type="link" onClick={() => navigate(`/quotations/${signing.project_id}/history/${row.source_quote_id}`)}>查看历史报价</Button> : row.action === "MIGRATED" ? "历史迁入" : "项目签单" },
          ]} />
      </details> : <span className="pd-signing-history-empty">暂无签单修改记录</span>}
    </section>
    {editing && mayManage && <ProjectSigningEditor signing={signing} onClose={() => setEditing(false)} onSaved={onSaved} onDenied={onDenied} />}
  </section>;
}
function SigningFields({ signing, memberOnly }: { signing: Schema["ProjectSigningSnapshot"]; memberOnly?: boolean }) {
  const file = signing.signing_file_id;
  return <dl className="pd-signing-facts">
    <div><dt>AIDP 项目 ID</dt><dd>{signing.aidp_project_id ? <Typography.Text copyable>{signing.aidp_project_id}</Typography.Text> : "—"}</dd></div>
    <div><dt>AIDP 子项目 ID</dt><dd>{signing.aidp_subproject_id ? <Typography.Text copyable>{signing.aidp_subproject_id}</Typography.Text> : "—"}</dd></div>
    <div><dt>确认时间（北京时间）</dt><dd>{signing.signing_confirmed_at ? formatDateTime(signing.signing_confirmed_at) : "—"}</dd></div>
    {!memberOnly && <div><dt>签单凭证</dt><dd>{file ? <FilePreviewLink fileId={file} label={signing.signing_file_name || "查看凭证"} /> : "未记录"}</dd></div>}
    {signing.remarks && <div className="pd-signing-remarks"><dt>备注</dt><dd>{signing.remarks}</dd></div>}
  </dl>;
}
