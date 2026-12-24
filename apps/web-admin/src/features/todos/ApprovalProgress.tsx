import { useCallback, useState } from "react";
import { Button, Collapse, Descriptions, Empty, Space } from "antd";
import { result, type Schema } from "../projects/api";
import { erpApi } from "../../shared/api/client";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { OperationTimeline } from "../audit/BusinessAudit";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { EnumTag } from "../../shared/presentation/EnumTag";

type Task = Schema["TodoOut"];
const channels: Record<string,string> = { WEB:"网页", CLI:"CLI 委托", FEISHU_SYNC:"飞书同步", SYSTEM_JOB:"系统处理", OPEN_API:"开放接口" };
const modes: Record<string,string> = { ROLE_POOL:"角色权限池", DEPARTMENT_POOL:"部门池", PERSON:"指定人员" };
const workSourceLabels: Record<string, string> = {
  "project-signing": "项目签单",
  "project-quotation": "项目报价",
  quotation: "项目报价",
  "project-invoice": "项目开票",
  invoice: "项目开票",
  "billing-application": "开票申请",
  "project-startup": "项目启动资料",
  "project-trial": "项目试标",
  acceptance: "项目验收",
};
const decisionReasonLabels: Record<string, string> = {
  PROJECT_TERMINAL: "项目已终止",
  CONFIRMED: "已确认签单",
  NOT_REQUIRED: "无需签单",
  QUOTED: "已完成报价",
  PROJECT_STATUS_CHANGED: "项目状态已变更",
  INVOICED: "已完成开票",
  COMPLETED: "已完成处理",
  CANCELLED: "已取消",
  CANCELED: "已取消",
};

function formatWorkSource(source: string): string {
  const trimmed = source.trim();
  if (!trimmed) return "—";
  const prefix = trimmed.split(":")[0]?.toLowerCase() ?? "";
  return workSourceLabels[prefix] ?? trimmed;
}

function formatDecisionReason(reason: string): string {
  const trimmed = reason.trim();
  if (!trimmed) return "—";
  return decisionReasonLabels[trimmed] ?? trimmed;
}

export function HandlerSummary({task}:{task:Task}) {
  const [expanded,setExpanded] = useState(false);
  if (task.status !== "PENDING") return <Space orientation="vertical" size={0}>
    <span>{task.handled_by_name || "历史未记录"}</span>
    <span className="todo-muted">{task.handled_by_department} {channels[task.handled_channel ?? ""]}</span>
  </Space>;
  const names = task.pending_candidates ?? [];
  return <Space orientation="vertical" size={0}>
    {task.pending_departments?.join("、") || modes[task.assignee_scope_mode ?? ""] || "历史未记录"}
    {task.type === "TRIAL_FAILURE_CONFIRM" && task.assignee_scope_mode === "ROLE_POOL" && names.length === 0
      ? <span role="status">提交时无候选人，请核对审批权限</span>
      : <span>{(expanded ? names : names.slice(0,3)).join("、")}</span>}
    {names.length > 3 && <Button size="small" type="link" onClick={e=>{e.stopPropagation();setExpanded(!expanded);}}>{expanded ? "收起" : `展开全部 ${names.length} 人`}</Button>}
  </Space>;
}

export function ApprovalProgress({task}:{task:Task}) {
  return <Descriptions column={{xs:1,md:2}} size="small" bordered styles={{ label: { whiteSpace: "nowrap", width: 96 } }} items={[
    {key:"node",label:"节点",children:task.current_node_name},
    {key:"status",label:"结果",children:task.work_item_id ? <EnumTag domain="todo" value={task.status === "DONE" ? "DONE" : "CLOSED"} /> : <EnumTag domain="todo" value={task.status}/>},
    {key:"handler",label:task.status==="PENDING" ? "待审人" : "办理人",children:<HandlerSummary task={task}/>},
    {key:"date",label:task.handled_at ? "处理时间" : "提交时间",children:formatDateTime(task.handled_at || task.created_at)},
    ...(task.round ? [{key:"round",label:"轮次",children:task.round}] : []),
    ...(task.work_source ? [{key:"source",label:"来源",children:formatWorkSource(task.work_source)}] : []),
    ...(task.submitted_by_name ? [{key:"proxy",label:"代提人",children:task.submitted_by_name}] : []),
    ...(task.decision_reason ? [{key:"reason",label:"处理意见",children:formatDecisionReason(task.decision_reason)}] : []),
  ]}/>;
}


const progressTypes = {
  project_initiation_request:"PROJECT_INITIATION",
  project_trial:"TRIAL_FAILURE_CONFIRM",
  project_quote:"PROJECT_QUOTATION",
  acceptance_batch:"PROJECT_ACCEPTANCE",
  attendance_month_change:"PM_MONTH_ATTENDANCE",
} as const;
type ProgressProps = { objectType:keyof typeof progressTypes; objectId:number };

function ApprovalRounds({objectType,objectId}: ProgressProps) {
  const state=useResource(useCallback((signal:AbortSignal)=>result(erpApi.GET("/api/v1/approvals/progress",{
    params:{query:{kind:progressTypes[objectType],object_id:objectId}},signal,
  })),[objectType,objectId]),{refreshOnPermissionsChanged:true,preserveDataOnReload:true,preserveDataOnError:true});
  if (!state.data) return <ResourceState error={state.error} reload={state.reload}/>;
  return <Space orientation="vertical" style={{width:"100%"}}>
    {state.data.items.length ? state.data.items.map(task=><ApprovalProgress key={task.id} task={task}/>) :
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无审批记录"/>}
    <Button onClick={state.reload} loading={state.loading}>刷新</Button>
  </Space>;
}

export function ApprovalHistory(props:ProgressProps){
  return <Space orientation="vertical" style={{width:"100%"}}>
    <Collapse items={[{key:"progress",label:"审批进度",children:<ApprovalRounds {...props}/>}]} destroyOnHidden/>
    <OperationTimeline {...props}/>
  </Space>;
}
