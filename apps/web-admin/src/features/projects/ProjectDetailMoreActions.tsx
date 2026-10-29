import { useCallback } from "react";
import { Button, Dropdown, type MenuProps } from "antd";
import { DownOutlined } from "@ant-design/icons";
import type { Schema } from "./api";
import { useResource } from "./useResource";
import { amendmentApi } from "../quotations/amendmentApi";
import { ProjectLifecycle } from "./ProjectLifecycle";

type Props = {
  id: number; version: number; flowRevision?: number; canCreateChild: boolean; canAmend: boolean;
  canViewHistory: boolean; canReassign: boolean; canVoid: boolean;
  lifecycleActions: Schema["DeliveryAction"]["action"][];
  navigate: (path: string) => void; onMode: (mode: "reassign" | "void") => void;
  onChanged: () => void; onDenied: (error: Error) => void;
};

export function ProjectDetailMoreActions(props: Props) {
  const { id, canAmend, navigate } = props;
  const amendment = useResource(useCallback(async (signal: AbortSignal) => canAmend
    ? await amendmentApi.context(id, signal).then(row => row.capabilities.can_apply || row.capabilities.can_request) : false, [id, canAmend]), { refreshOnPermissionsChanged: true });
  return <ProjectLifecycle projectId={id} projectVersion={props.version} flowRevision={props.flowRevision} actions={props.lifecycleActions} onChanged={props.onChanged} onDenied={props.onDenied} renderActions={lifecycle => {
    const items: NonNullable<MenuProps["items"]> = [];
    if (props.canCreateChild) items.push({ key: "child", label: "发起子项目立项", onClick: () => navigate(`/applications/subprojects/new/parent/${id}`) });
    if (canAmend && amendment.data) items.push({ key: "amend", label: "修改报价", onClick: () => navigate(`/quotations/${id}/amend`) });
    items.push(...lifecycle);
    if (props.canViewHistory) items.push({ key: "history", label: "状态记录", onClick: () => navigate(`/projects/${id}/history`) });
    if (items.length && (props.canReassign || props.canVoid)) items.push({ type: "divider" });
    if (props.canReassign) items.push({ key: "reassign", label: "改派 PM", onClick: () => props.onMode("reassign") });
    if (props.canVoid) items.push({ key: "void", label: "作废项目", danger: true, onClick: () => props.onMode("void") });
    return items.length ? <Dropdown menu={{ items }} trigger={["click"]}><Button>更多操作 <DownOutlined aria-hidden /></Button></Dropdown> : null;
  }} />;
}
