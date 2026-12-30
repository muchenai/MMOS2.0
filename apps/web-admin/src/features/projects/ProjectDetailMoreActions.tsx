import { useCallback, useState } from "react";
import { Alert, Button, Dropdown, Form, Input, Modal, type MenuProps } from "antd";
import { DownOutlined } from "@ant-design/icons";
import { reasonTextAreaProps } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { api, ApiError, type Schema } from "./api";
import { refreshTodos } from "../todos/api";
import { useMutation, useResource } from "./useResource";
import { amendmentApi } from "../quotations/amendmentApi";
import { ProjectLifecycle } from "./ProjectLifecycle";

type Props = {
  id: number; version: number; flowRevision?: number; canCreateChild: boolean; canAmend: boolean;
  projectName: string; canManualClose: boolean;
  canViewHistory: boolean; canReassign: boolean;
  lifecycleActions: Schema["DeliveryAction"]["action"][];
  navigate: (path: string) => void; onMode: (mode: "reassign") => void;
  onChanged: () => void; onDenied: (error: Error) => void;
};

export function ProjectDetailMoreActions(props: Props) {
  const { id, canAmend, navigate } = props;
  const [amendmentRequested, setAmendmentRequested] = useState(false);
  const amendment = useResource(
    useCallback(
      async (signal: AbortSignal) =>
        canAmend && amendmentRequested
          ? await amendmentApi.context(id, signal).then(row => row.capabilities.can_apply || row.capabilities.can_request)
          : false,
      [id, canAmend, amendmentRequested],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  const [closeKey, setCloseKey] = useState<string>();
  return <><ProjectLifecycle projectId={id} projectVersion={props.version} flowRevision={props.flowRevision} actions={props.lifecycleActions} onChanged={props.onChanged} onDenied={props.onDenied} renderActions={lifecycle => {
    const items: NonNullable<MenuProps["items"]> = [];
    if (props.canCreateChild) items.push({ key: "child", label: "发起子项目立项", onClick: () => navigate(`/applications/subprojects/new/parent/${id}`) });
    if (canAmend) {
      if (amendment.data) items.push({ key: "amend", label: "修改报价", onClick: () => navigate(`/quotations/${id}/amend`) });
      else if (amendmentRequested && amendment.loading) items.push({ key: "amend-loading", label: "检查报价修改权限…", disabled: true });
    }
    items.push(...lifecycle);
    if (props.canViewHistory) items.push({ key: "history", label: "状态记录", onClick: () => navigate(`/projects/${id}/history`) });
    if (items.length && props.canReassign) items.push({ type: "divider" });
    if (props.canReassign) items.push({ key: "reassign", label: "改派 PM", onClick: () => props.onMode("reassign") });
    if (props.canManualClose) items.push({
      key: "manual-close", label: "项目结束", danger: true, onClick: () => setCloseKey(createIdempotencyKey()),
    });
    const hasMenu = items.length > 0 || canAmend;
    if (hasMenu && !items.length) items.push({ key: "none", label: "暂无可用操作", disabled: true });
    return hasMenu
      ? <Dropdown menu={{ items }} trigger={["click"]} onOpenChange={open => { if (open && canAmend && !amendmentRequested) setAmendmentRequested(true); }}><Button>更多操作 <DownOutlined aria-hidden /></Button></Dropdown>
      : null;
  }} />
    {props.canManualClose && closeKey && <ManualClose {...props} requestKey={closeKey} cancel={() => setCloseKey(undefined)} />}
  </>;
}

function ManualClose({ id, projectName, version, requestKey, cancel, onChanged, onDenied }: Props & {
  requestKey: string; cancel: () => void;
}) {
  const [form] = Form.useForm<{ reason: string }>();
  const mutation = useMutation(onDenied);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  return <Modal open title="项目结束" okText="确认结束" cancelText="取消"
    okButtonProps={{ danger: true, disabled: stale }} confirmLoading={mutation.pending}
    onCancel={() => !mutation.pending && cancel()} onOk={() => form.submit()}>
    <p>{projectName}</p>
    <Alert type="warning" showIcon title="结束后将终止未完成的报价和招聘等事项，已提交的验收和结算继续办理。" />
    {mutation.error && <Alert type="error" title={mutation.error.message}
      action={stale && <Button onClick={onChanged}>刷新数据</Button>} />}
    <Form layout="vertical" form={form} disabled={mutation.pending || stale} onFinish={({ reason }) => {
      void mutation.run(() => api.closeProject(id, { version, reason: reason.trim(), idempotency_key: requestKey }), () => {
        cancel();
        refreshTodos();
        onChanged();
      });
    }}>
      <Form.Item name="reason" label="结束原因" rules={[{ required: true, whitespace: true, message: "请填写结束原因" }]}>
        <Input.TextArea {...reasonTextAreaProps} maxLength={1000} rows={3} />
      </Form.Item>
    </Form>
  </Modal>;
}
