import { useCallback, useState } from "react";
import { Button, Space, Table, Typography } from "antd";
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
  return <Button type="link" className="project-signing-cell" aria-label="查看签单情况" onClick={() => navigate(`/projects/${projectId}/signing`)}><span>
    <ProjectSigningStatus summary={summary} />
    {summary.signing_confirmed_at && <small>{formatDateTime(summary.signing_confirmed_at)}</small>}
  </span></Button>;
}

type Props = { projectId: number; summary: Summary | null | undefined; navigate: (path: string) => void; onDenied: (e: Error) => void; onChanged: () => void; canManage?: boolean };
export function ProjectSigningDetails(props: Props) {
  if (!props.summary) return <p className="pd-empty">暂无签单查看权限，签单资料不可见。</p>;
  return <SigningResource {...props} />;
}
function SigningResource({ projectId, navigate, onDenied, onChanged, canManage = true }: Props) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try { return await signingApi.detail(projectId, signal); }
    catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied(error);
      throw error;
    }
  }, [projectId, onDenied]), { refreshOnPermissionsChanged: true });
  const deny = (error: Error) => { state.deny(error); onDenied(error); };
  return state.data ? <SigningContent key={`${projectId}:${state.data.version}`} signing={state.data} canManage={canManage} navigate={navigate} onDenied={deny} onSaved={() => { refreshTodos(); state.reload(); onChanged(); }} /> : <ResourceState error={state.error} reload={state.reload} />;
}
function SigningContent({ signing, canManage, navigate, onDenied, onSaved }: {
  signing: Schema["ProjectSigningOut"]; canManage: boolean; navigate: (path: string) => void; onDenied: (e: Error) => void; onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const mayManage = canManage && signing.can_manage;
  return <div className="pd-signing">
    <div className="pd-signing-summary">
      <ProjectSigningStatus summary={signing} />
      <Typography.Text type="secondary">{signing.required ? "需要签单，由 PMO 维护，可在立项后补录。" : "本项目无需签单。"}</Typography.Text>
      {mayManage && <Button onClick={() => setEditing(true)}>{signing.state === "CONFIRMED" ? "修改签单" : "填写签单"}</Button>}
    </div>
    <SigningFields signing={signing} />
    <Typography.Paragraph type="secondary">最后维护：{signing.updated_by_name || "未记录"} · {signing.updated_at ? formatDateTime(signing.updated_at) : "未记录"}</Typography.Paragraph>
    <section aria-label="签单修改记录">
      <Typography.Title level={5}>签单修改记录</Typography.Title>
      <Table<Schema["ProjectSigningHistoryOut"]> rowKey="id" size="small" dataSource={signing.history} pagination={false} scroll={{ x: 620 }} locale={{ emptyText: "暂无签单修改记录" }}
        expandable={{ expandedRowRender: row => <div>{row.before && <><Typography.Title level={5}>修改前</Typography.Title><SigningFields signing={row.before} /></>}<Typography.Title level={5}>修改后</Typography.Title><SigningFields signing={row.after} /></div> }}
        columns={[
          { title: "版本", dataIndex: "version", width: 70 },
          { title: "操作时间", dataIndex: "recorded_at", render: formatDateTime, width: 160 },
          { title: "动作", dataIndex: "action", render: (value: string) => ({ CONFIRMED: "确认签单", UPDATED: "修改签单", MIGRATED: "历史迁入" })[value] || value, width: 100 },
          { title: "操作人", dataIndex: "actor_name", width: 100 },
          { title: "原因", dataIndex: "reason", render: (value: string) => value || "—" },
          { title: "来源", render: (_, row) => signing.can_view_quotation && row.source_quote_id ? <Button type="link" onClick={() => navigate(`/quotations/${signing.project_id}/history/${row.source_quote_id}`)}>查看历史报价</Button> : row.action === "MIGRATED" ? "历史迁入" : "项目签单" },
        ]} />
    </section>
    {editing && mayManage && <ProjectSigningEditor signing={signing} onClose={() => setEditing(false)} onSaved={onSaved} onDenied={onDenied} />}
  </div>;
}
function SigningFields({ signing }: { signing: Schema["ProjectSigningSnapshot"] }) {
  const file = signing.signing_file_id;
  const previewable = ["image/png", "image/jpeg", "image/webp", "application/pdf"].includes(signing.signing_file_content_type);
  return <dl className="pd-field-grid pd-signing-fields">
    <div className="pd-field"><dt>AIDP项目ID</dt><dd>{signing.aidp_project_id ? <Typography.Text copyable>{signing.aidp_project_id}</Typography.Text> : "未填写"}</dd></div>
    <div className="pd-field"><dt>AIDP子项目ID</dt><dd>{signing.aidp_subproject_id ? <Typography.Text copyable>{signing.aidp_subproject_id}</Typography.Text> : "未填写"}</dd></div>
    <div className="pd-field"><dt>确认时间（北京时间）</dt><dd>{signing.signing_confirmed_at ? formatDateTime(signing.signing_confirmed_at) : "未记录"}</dd></div>
    <div className="pd-field"><dt>签单凭证</dt><dd>{file ? <Space wrap>
      <Typography.Link href={`/api/v1/integrations/files/${file}/download`} target="_blank" rel="noreferrer">{signing.signing_file_name || "下载凭证"}</Typography.Link>
      {previewable && <Typography.Link href={`/api/v1/integrations/files/${file}/preview`} target="_blank" rel="noreferrer">预览凭证</Typography.Link>}
    </Space> : "未记录"}</dd></div>
    <div className="pd-field pd-field--wide"><dt>备注</dt><dd>{signing.remarks || "未填写"}</dd></div>
  </dl>;
}
