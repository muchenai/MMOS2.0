import { useRef, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Space, Table, Typography } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { permissionApi, scopeLabels, type State } from "./api";
import { OperationTable } from "./PermissionManagementPage";

export function PermissionDeleteDialog({ initial, data, onClose, onSaved, onDenied }: {
  initial: State["bindings"][number]; data: State; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void;
}) {
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<Schema["AuthorizationPreview"]>();
  const [validation, setValidation] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const generation = useRef(0);
  const close = () => { generation.current++; setPreview(undefined); onClose(); };
  const mutation = useMutation(error => { close(); onDenied(error); });
  const named = (id: number | null | undefined, rows: { id: number; name: string }[], label: string) => id == null ? null : `${rows.find(row => row.id === id)?.name ?? label} (#${id})`;
  const target = [named(initial.department_id, data.departments, "部门"), named(initial.position_id, data.positions, "职位"), named(initial.person_id, data.people, "人员")].filter(Boolean).join(" / ");
  const body = (): Schema["AuthorizationDelete"] => ({ kind: initial.kind as "binding" | "exception", id: initial.id!, reason });
  const previewDeletion = () => {
    if (mutation.pending) return;
    generation.current++;
    setPreview(undefined);
    if (!reason.trim() || reason.length > 1000) { setValidation("请填写删除原因（最多 1000 字）。"); return; }
    setValidation("");
    const version = generation.current;
    void mutation.run(() => permissionApi.deletePreview(body()), value => { if (version === generation.current) setPreview(value); });
  };
  const deny = initial.effect === "deny" || initial.scopes?.some(scope => "effect" in scope && scope.effect === "deny");
  return <Modal open title="删除授权并归档" width={1000} styles={{ body: { maxHeight: "75vh", overflowY: "auto" } }} footer={null} onCancel={close} closable={!submitting} mask={{ closable: !submitting }} keyboard={!submitting} destroyOnHidden>
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert type="warning" showIcon title="确认后撤销此单条授权，原始配置永久归档，不支持恢复。" description="必须先预览权限变化；修改删除原因或提交失败后需重新预览。预览有效期为 300 秒。" />
      {deny && <Alert type="error" showIcon title="删除明确禁止规则可能扩大人员可访问的数据范围，请仔细核对删除前后权限。" />}
      <Descriptions bordered column={{ xs: 1, sm: 2 }} styles={{ label: { width: 120, whiteSpace: "nowrap" } }} items={[
        { key: "id", label: "记录编号", children: `#${initial.id}` },
        { key: "kind", label: "记录类型", children: initial.kind === "binding" ? "角色授权" : initial.effect === "deny" ? "人员明确禁止" : "人员额外授予" },
        { key: "target", label: "授权对象", children: target },
        { key: "role", label: "角色", children: named(initial.role_id, data.roles, "角色") ?? "无（独立人员例外）" },
        { key: "descendants", label: "包含下级成员", children: initial.include_descendants ? "是" : "否" },
        { key: "active", label: "配置状态", children: initial.is_active ? "启用" : "停用" },
        { key: "validity", label: "有效期", children: `${initial.valid_from ? formatDateTime(initial.valid_from) : "立即"} — ${initial.valid_until ? formatDateTime(initial.valid_until) : "长期"}` },
        { key: "reason", label: "原始原因", children: initial.reason },
      ]} />
      <Table size="small" pagination={false} rowKey="permission_code" dataSource={initial.scopes ?? []} scroll={{ x: 650 }} columns={[
        { title: "操作权限", render: (_, row) => data.catalog.find(item => item.code === row.permission_code)?.name ?? row.permission_code },
        { title: "数据范围", render: (_, row) => scopeLabels[row.scope] ?? row.scope },
        { title: "指定范围", render: (_, row) => [...(row.department_ids ?? []).map(id => named(id, data.departments, "部门")), ...(row.person_ids ?? []).map(id => named(id, data.people, "人员"))].join("、") || "无需指定" },
      ]} />
      <Form layout="vertical"><Form.Item label="删除原因" required><Input.TextArea aria-label="删除原因" disabled={submitting} maxLength={1000} showCount value={reason} onChange={event => { generation.current++; setReason(event.target.value); setPreview(undefined); setValidation(""); }} /></Form.Item></Form>
      {(validation || mutation.error) && <Alert type="error" showIcon title={validation || mutation.error?.message} />}
      {preview && <><Typography.Title level={5}>影响预览：{preview.affected_count} 人 · 配置版本 {preview.revision}</Typography.Title><Alert type="warning" title={preview.notice} /><Table rowKey="person_id" dataSource={preview.changes} columns={[{ title: "受影响人员", dataIndex: "name" }]} expandable={{ expandedRowRender: row => <><Typography.Text strong>删除前</Typography.Text><OperationTable rows={row.before} data={data} /><Typography.Text strong>删除后</Typography.Text><OperationTable rows={row.after} data={data} /></> }} /></>}
      <Space wrap><Button onClick={previewDeletion} loading={mutation.pending}>预览删除影响</Button><Button danger type="primary" disabled={!preview || mutation.pending} onClick={() => {
        if (!preview || mutation.pending) return;
        const token = preview.preview_token;
        generation.current++;
        setPreview(undefined);
        setSubmitting(true);
        void mutation.run(() => permissionApi.deleteAuthorization({ ...body(), preview_token: token }), onSaved).finally(() => setSubmitting(false));
      }}>确认撤销并归档</Button><Button disabled={submitting} onClick={close}>取消</Button></Space>
    </Space>
  </Modal>;
}
