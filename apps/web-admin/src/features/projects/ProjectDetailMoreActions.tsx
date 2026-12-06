import { useCallback, useState } from "react";
import { Button, Dropdown, type MenuProps } from "antd";
import { DownOutlined } from "@ant-design/icons";
import type { Schema } from "./api";
import { useResource } from "./useResource";
import { amendmentApi } from "../quotations/amendmentApi";
import { ProjectLifecycle } from "./ProjectLifecycle";

type Props = {
  id: number; version: number; flowRevision?: number; canCreateChild: boolean; canAmend: boolean;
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
  return <ProjectLifecycle projectId={id} projectVersion={props.version} flowRevision={props.flowRevision} actions={props.lifecycleActions} onChanged={props.onChanged} onDenied={props.onDenied} renderActions={lifecycle => {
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
    const hasMenu = items.length > 0 || canAmend;
    if (hasMenu && !items.length) items.push({ key: "none", label: "暂无可用操作", disabled: true });
    return hasMenu
      ? <Dropdown menu={{ items }} trigger={["click"]} onOpenChange={open => { if (open && canAmend && !amendmentRequested) setAmendmentRequested(true); }}><Button>更多操作 <DownOutlined aria-hidden /></Button></Dropdown>
      : null;
  }} />;
}
