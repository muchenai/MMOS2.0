import { useCallback, useEffect, useRef } from "react";
import type { InputRef } from "antd";
import { refreshTodos } from "../todos/api";
import { Alert, Button, Card, Form, Input, Space, Typography } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { startupApi } from "./startupApi";
import { useMutation, useResource } from "./useResource";
import { ResourceState } from "./ResourceState";
import type { Schema } from "./api";
import { ProjectOutputConfig } from "./ProjectOutputConfig";

type Kind = Schema["StartupLinkInput"]["kind"];
const labels: Record<Kind, string> = { MANAGEMENT: "项目管理表", OUTPUT: "产出表" };
const conditionLabels: Record<string, string> = { ...labels, QUOTATION: "报价完成" };

function LinkForm({ kind, detail, projectId, onChanged, onDenied, focus = false }: {
  kind: Kind; detail: Schema["ProjectStartupOut"]; projectId: number;
  onChanged: () => void; onDenied: (error: Error) => void; focus?: boolean;
}) {
  const mutation = useMutation(onDenied);
  const command = useRef<{ url: string; key: string } | null>(null);
  const input = useRef<InputRef>(null);
  useEffect(() => {
    if (focus) {
      input.current?.focus({ preventScroll: true });
      input.current?.input?.scrollIntoView?.({ block: "center" });
    }
  }, [focus]);
  return <Form name={`startup-${projectId}-${kind}`} layout="vertical" initialValues={{ url: detail.links[kind]?.url ?? "" }}
    onFinish={({ url }: { url: string }) => {
      const cleaned = url.trim();
      if (!command.current || command.current.url !== cleaned) command.current = { url: cleaned, key: createIdempotencyKey() };
      void mutation.run(() => startupApi.submit(projectId, {
        kind, url: cleaned, version: detail.project_version, idempotency_key: command.current!.key,
      }), onChanged);
    }}>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    <Form.Item label={`${labels[kind]}链接`} name="url" rules={[
      { required: true, whitespace: true, message: "请填写链接" },
      { type: "url", message: "请填写有效的HTTP(S)链接" },
      { pattern: /^https?:\/\//i, message: "仅支持HTTP(S)链接" },
    ]}><Input ref={input} maxLength={2000} disabled={mutation.pending} placeholder="https://" /></Form.Item>
    <Button htmlType="submit" loading={mutation.pending}>保存{labels[kind]}</Button>
  </Form>;
}

export function ProjectStartup({ projectId, projectCode, projectName, onChanged, onDenied, focusKind }: {
  projectId: number; projectCode?: string; projectName?: string; onChanged: () => void; onDenied: (error: Error) => void; focusKind?: Kind;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => startupApi.detail(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  const repair = useMutation(error => { state.deny(error); onDenied(error); });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const detail = state.data;
  if (detail.flow_revision !== 7) return null;
  const changed = () => { refreshTodos(); state.reload(); onChanged(); };
  const denied = (error: Error) => { state.deny(error); onDenied(error); };
  return <Card title="启动资料" size="small" style={{ marginBottom: 16 }}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {detail.project_status === "WAITING_START" && <Typography.Text>{detail.quotation_deferred ? (detail.has_effective_quote ? "报价已生效" : "待补报价 · 验收前补齐") : "报价与启动资料齐全后自动启动"}</Typography.Text>}
      {detail.progression_status === "FAILED" && <Alert type="warning" showIcon title="资料已保存，流程更新未完成" description="无需重新填写资料，可重试更新。" />}
      {repair.error && <Alert type="error" title={repair.error.message} />}
      {detail.progression_status === "FAILED" && (detail.can_retry || detail.can_submit) && <Button loading={repair.pending} onClick={() => void repair.run(() => startupApi.retry(projectId), changed)}>重试更新</Button>}
      {detail.project_status === "WAITING_START" && detail.missing_conditions.length > 0 && <Typography.Text type="secondary">待完成：{detail.missing_conditions.map(key => conditionLabels[key] ?? key).join("、")}</Typography.Text>}
      {!detail.can_submit && <Typography.Text type="secondary">由项目所属PM提交启动资料</Typography.Text>}
      {(["MANAGEMENT"] as const).map(kind => detail.can_submit_management
        ? <LinkForm key={`${kind}:${detail.links[kind]?.url ?? ""}`} kind={kind} focus={kind === focusKind} detail={detail} projectId={projectId} onChanged={changed} onDenied={denied} />
        : <div key={kind}>{detail.links[kind]
          ? <Typography.Link href={detail.links[kind].url} target="_blank" rel="noreferrer">查看{labels[kind]}</Typography.Link>
          : <Typography.Text type="secondary">{labels[kind]}：未提交</Typography.Text>}</div>)}
      {detail.links.OUTPUT?.source_kind === "HISTORICAL" && <div>
        <Typography.Link href={detail.links.OUTPUT.url} target="_blank" rel="noreferrer">查看历史产出资料</Typography.Link>
        <Alert type="warning" title="历史产出资料尚未校验，请配置产出表完成来源校验。" />
      </div>}
      {(focusKind === "OUTPUT" || detail.project_status !== "WAITING_START" || detail.missing_conditions.includes("OUTPUT")) && (detail.can_manage_output
        ? <ProjectOutputConfig projectId={projectId} projectCode={projectCode} projectName={projectName} initialUrl={detail.links.OUTPUT?.url} onDenied={denied} focusEditor={focusKind === "OUTPUT"} onSaved={() => { state.reload(); onChanged(); }} />
        : <>
          {detail.links.OUTPUT?.url && detail.links.OUTPUT.source_kind !== "HISTORICAL" && <Typography.Link href={detail.links.OUTPUT.url} target="_blank" rel="noreferrer">查看产出表</Typography.Link>}
          {detail.links.OUTPUT?.file_name && <Typography.Text>产出文件：{detail.links.OUTPUT.file_name}</Typography.Text>}
          {detail.links.OUTPUT && !detail.links.OUTPUT.validated && detail.links.OUTPUT.source_kind !== "HISTORICAL" && <Alert type="warning" title="历史产出资料尚未校验，请配置产出表完成来源校验。" />}
          <Typography.Text type="secondary">缺少产出来源维护权限，请联系管理员。</Typography.Text>
        </>)}
    </Space>
  </Card>;
}
