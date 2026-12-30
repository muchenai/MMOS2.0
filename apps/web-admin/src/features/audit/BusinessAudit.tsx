import { useCallback, useState } from "react";
import { Alert, Button, Collapse, DatePicker, Descriptions, Empty, InputNumber, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { erpApi } from "../../shared/api/client";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { QUOTED_EFFICIENCY_LABEL, formatQuotedEfficiency } from "../../shared/presentation/quotedEfficiency";
import { result, type Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";

const modes: Record<string, string> = {
  SELF: "本人操作", PA_DELEGATED: "PA 代操作", QA_DELEGATED: "QA 代操作", PMO_INTERVENTION: "PMO 干预",
  SHARED_POOL_CLAIM: "共享池处理", HR_FINANCE_OVERRIDE: "职能纠错",
  EXTERNAL_APPROVAL_SYNC: "飞书同步", SYSTEM_AUTOMATION: "系统执行",
};
const channels: Record<string,string> = { WEB: "网页", CLI: "CLI 委托", FEISHU_SYNC: "飞书同步", SYSTEM_JOB: "系统任务", OPEN_API: "开放接口" };
const statuses: Record<string,string> = { PENDING: "待发送", SENDING: "发送中", SENT: "成功", FAILED: "失败", UNCONFIRMED: "待核对" };
const domains: Record<string,string> = { PROJECT:"项目", APPROVAL:"审批", HR:"人事", FINANCE:"财务", SYSTEM:"系统" };
const labels: Record<string,string> = {
  project_name:"项目名称", project_code:"项目编号", pm_id:"责任 PM", pa_ids:"PA", qa_lead_ids:"QA 负责人", deputy_pm_id:"代理 PM", mentor_pm_id:"带教 PM",
  version:"版本", status:"状态", decision:"决定", round:"轮次", key_progress:"关键进展", remarks:"备注", management_document_url:"管理文档", started_on:"开始日期", ended_on:"结束日期",
  failure_reason_code:"失败原因", responsibility_code:"责任方", failure_category:"失败分组", price_changed:"改价", result:"结果", permission:"授权项", assignment_id:"委派编号", permission_revision:"权限版本", project_id:"项目编号", task_id:"任务编号", assignment_version:"分派版本", object_type:"对象类型", object_id:"对象编号", action:"操作", audience:"办理范围", work_item_id:"工作项编号",
  starts_on:"生效日期", ends_on:"截止日期", rest_mode:"调休类型", return_mode:"归还方式", resolution_kind:"结束方式", actual_returned_on:"实际归还日期", restored_on:"实际恢复日期", decision_reason:"确认意见", represented_pm_id:"代表 PM", arrangement_id:"调配安排", person_id:"人员",
  quoted_efficiency: QUOTED_EFFICIENCY_LABEL,
};
const options = (dict: Record<string,string>) => Object.entries(dict).map(([value,label])=>({value,label}));
const value = (entry: unknown) => entry == null ? "—" : Array.isArray(entry) ? entry.join("、") : typeof entry === "boolean" ? (entry ? "是" : "否") : String(entry);
// 报价人效 is stored with six decimals; show it like the pages do and keep an explicit 空 for cleared values.
const changeValue = (field: string, entry: unknown) => field === "quoted_efficiency" ? formatQuotedEfficiency(entry as string | null) ?? "空" : value(entry);
const fallbackObjectTypeLabels: Record<string, string> = {
  project_initiation_request: "立项申请",
  project: "项目",
  project_quote: "项目报价",
  requirement: "需求",
  project_trial: "项目试标",
  acceptance_batch: "项目验收单",
  training_notification: "培训通知",
  employment_contract: "劳动合同",
  customer_contacts: "客户联系人",
  authorization: "权限配置",
  personnel_schedule: "人员调配",
};
const fallbackActionLabels: Record<string, string> = {
  "application.submitted": "提交立项",
  "application.approved": "通过立项",
  "application.returned": "退回立项",
  "application.draft_saved": "保存立项草稿",
  "subproject.draft_saved": "保存子项目草稿",
  "subproject.withdrawn": "撤回子项目",
  "project.reassigned": "改派责任人",
  "project.created_from_application": "立项生效",
  "project.updated": "维护项目资料",
  "quotation.create": "创建报价",
  "quotation.submit": "提交报价",
  "quotation.approve": "审核通过报价",
  "quotation.return": "退回报价",
  "requirement.created": "创建需求",
  "requirement.updated": "编辑需求",
  "project_training.notification": "发送培训定时通知",
  "employment_contract.historical_deleted": "删除历史合同",
  "customer_contacts.read": "查看客户联系人",
  "personnel_schedule.roster_confirmed": "确认初始在项名单",
  "personnel_schedule.release_published": "设置预计释放",
  "personnel_schedule.release_changed": "修改预计释放时间",
  "personnel_schedule.release_withdrawn": "取消预计释放",
  "personnel_schedule.transfer_requested": "申请长期使用",
  "personnel_schedule.transfer_confirmed": "同意长期使用",
  "personnel_schedule.transfer_rejected": "拒绝长期使用",
  "personnel_schedule.transfer_changed": "修改长期使用计划",
  "personnel_schedule.transfer_cancelled": "取消长期使用",
  "personnel_schedule.transfer_activated": "长期使用生效",
  "personnel_schedule.loan_requested": "申请短期使用",
  "personnel_schedule.loan_confirmed": "同意短期使用",
  "personnel_schedule.loan_rejected": "拒绝短期使用",
  "personnel_schedule.loan_cancelled": "取消短期使用",
  "personnel_schedule.loan_started": "短期使用开始",
  "personnel_schedule.loan_returned": "归还短期使用",
  "personnel_schedule.loan_ended": "短期使用结束",
  "personnel_schedule.rest_planned": "安排实习调休",
  "personnel_schedule.rest_edited": "修改调休计划",
  "personnel_schedule.rest_recalled": "提前召回调休",
  "personnel_schedule.rest_converted_to_direct": "转为直接调休",
  "personnel_schedule.planned_rest_expired": "预计调休到期归队",
  "personnel_schedule.planned_rest_early_returned": "预计调休领用提前归还",
  "personnel_schedule.rest_cancelled": "取消调休",
  "personnel_schedule.rest_started": "开始实习调休",
  "personnel_schedule.rest_claimed": "提取调休人员",
  "personnel_schedule.rest_claim_cancelled": "取消调休提取",
  "personnel_schedule.rest_resumed": "调休恢复工作",
  "personnel_schedule.rest_corrected": "出勤复检更正调休",
};
function displayAuditLabel(raw: string): string {
  const trimmed = raw.trim();
  const match = /^([a-z][a-z0-9_]*)\s*#(\d+)$/.exec(trimmed);
  if (match) {
    if (match[1] === "personnel_schedule") return "人员调配记录";
    const translated = fallbackObjectTypeLabels[match[1]];
    return translated ? `${translated} #${match[2]}` : raw;
  }
  if (trimmed === "personnel_schedule") return "人员调配记录";
  return raw;
}
function displayAuditAction(raw: string): string {
  if (fallbackActionLabels[raw]) return fallbackActionLabels[raw];
  if (raw.startsWith("personnel_schedule.")) return "办理人员调配";
  return raw;
}
type Filters = {actor?:string; owner?:string; acting_mode?:string; domain?:string; channel?:string; project_id?:number; object_id?:number; command_id?:string; grant_id?:string; execution_id?:string; request_id?:string; delegated_only?:boolean; date_from?:string; date_to?:string};
type Entry = Schema["BusinessAuditEntry"];
type AuditProps = { source: "PROJECT" | "CLI" | "AUDIT" | "MESSAGE" | "OBJECT"; projectId?: number; batchKey?: string; objectType?: string; objectId?: number };

function AuditDetail({row}:{row:Entry}) {
  const fields = [
    ["申请编号", row.application_id], ["轮次", row.round], ["请求号", row.request_id], ["事件号", row.event_id],
    ["命令", row.command_id], ["授权标识", row.grant_id], ["执行号", row.execution_id], ["二次确认",row.confirmed_at ? formatDateTime(row.confirmed_at):""],
    ["作业",row.job_name], ["任务号",row.job_id],
    ...Object.entries(row.basis).map(([key, item]) => [labels[key] ?? key, value(item)]),
  ];
  return <Space orientation="vertical" style={{width:"100%"}}>
    <Descriptions size="small" column={{xs:1,md:2}} items={fields.filter(([,item]) => item).map(([label,item],i)=>({key:String(i),label,children:<Typography.Text copyable>{value(item)}</Typography.Text>}))}/>
    {row.changes.length > 0 && <Table size="small" pagination={false} rowKey="field" dataSource={row.changes} columns={[
      { title:"字段",dataIndex:"field",render:(key:string)=>labels[key] ?? key },
      { title:"原值",dataIndex:"before",render:(entry: unknown, change: { field: string })=>changeValue(change.field, entry) },
      { title:"新值",dataIndex:"after",render:(entry: unknown, change: { field: string })=>changeValue(change.field, entry) },
    ]}/>}
    {row.deliveries.map((d,i)=><Space key={i} wrap><Tag>{d.channel === "FEISHU" ? "飞书" : "站内"}</Tag>
      {statuses[d.status] ?? d.status}{d.sent_at && formatDateTime(d.sent_at)}{d.read_at && "已读"}{d.error_code}{d.receipt}
    </Space>)}
  </Space>;
}

export function BusinessAudit({source,projectId,batchKey,objectType,objectId}:AuditProps) {
  const [filters,setFilters]=useState<Filters>({});
  const [showRoutineNotifications, setShowRoutineNotifications] = useState(false);
  const [showDraftSaves, setShowDraftSaves] = useState(false);
  const [page,setPage]=useState(1);
  const [error,setError]=useState("");
  const update = (patch:Filters) => { setFilters(current=>({...current,...patch})); setPage(1); };
  const supportsRoutineFilter = source === "AUDIT";
  const supportsDraftFilter = source === "OBJECT" && objectType === "project_initiation_request";
  const query = useCallback(()=>({
    source,
    page,
    project_id:projectId,
    batch_key:batchKey,
    object_type:objectType,
    object_id:objectId,
    ...(supportsRoutineFilter && !showRoutineNotifications ? { exclude_routine_notifications: true } : {}),
    ...(supportsDraftFilter && !showDraftSaves ? { exclude_drafts: true } : {}),
    ...filters,
  }),[source,page,projectId,batchKey,objectType,objectId,supportsRoutineFilter,showRoutineNotifications,supportsDraftFilter,showDraftSaves,filters]);
  const state=useResource(useCallback(async (signal:AbortSignal)=>{
    const params = { query: query() };
    try {
      return await result(erpApi.GET("/api/v1/audit/operations",{params,signal}));
    } catch (cause) {
      if (signal.aborted) throw cause;
      if (cause instanceof Error && cause.message === "网络连接异常，请稍后重试") {
        return await result(erpApi.GET("/api/v1/audit/operations",{params,signal}));
      }
      throw cause;
    }
  },[query]),{refreshOnPermissionsChanged:true,preserveDataOnReload:true,preserveDataOnError:true});
  const exportCsv=async()=>{
    setError("");
    try {
      const content=await result(erpApi.GET("/api/v1/audit/operations/export",{params:{query:query()}}));
      const url=URL.createObjectURL(new Blob(["\ufeff",content],{type:"text/csv;charset=utf-8"}));
      const link=document.createElement("a");
      link.href=url; link.download="业务操作审计.csv"; link.click(); URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : "导出失败"); }
  };
  const center = source==="CLI" || source==="AUDIT";
  const search = (key: "actor" | "owner" | "request_id" | "command_id" | "execution_id" | "grant_id", label:string) =>
    <ControlledSearchInput value={filters[key] ?? ""} aria-label={label} placeholder={label} style={{width:156}} onSearch={v=>update({[key]:v || undefined})}/>;
  return <Space orientation="vertical" style={{width:"100%"}}>
    <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
      <Space wrap>
        {center && <>
          {search("actor","实际操作人")}{search("owner","业务归属人")}
          <Select aria-label="业务域" allowClear placeholder="业务域" style={{width:104}} options={options(domains)} onChange={(v:string)=>update({domain:v})}/>
          <InputNumber aria-label="项目编号" min={1} precision={0} placeholder="项目编号" style={{width:96}} onChange={v=>update({project_id:v ?? undefined})}/>
          <InputNumber aria-label="单据编号" min={1} precision={0} placeholder="单据编号" style={{width:96}} onChange={v=>update({object_id:v ?? undefined})}/>
          <Select aria-label="操作身份" mode="multiple" allowClear placeholder="操作身份" style={{minWidth:148}} options={options(modes)} onChange={(v:string[])=>update({acting_mode:v.join(",")})}/>
          {source==="CLI" ? <>{search("grant_id","授权标识")}{search("command_id","命令")}{search("execution_id","执行号")}</> :
            <Select aria-label="操作渠道" allowClear placeholder="渠道" style={{width:118}} options={options(channels)} onChange={(v:string)=>update({channel:v})}/>}
          {search("request_id","请求号")}
          <DatePicker.RangePicker onChange={(_,dates)=>update({date_from:dates[0] || undefined,date_to:dates[1] || undefined})}/>
        </>}
        {source==="PROJECT" && <Space size={6}><Switch aria-label="仅看代操作和干预" checked={filters.delegated_only} onChange={v=>update({delegated_only:v})}/><span>仅看代操作和干预</span></Space>}
        {supportsRoutineFilter && <Space size={6}><Switch size="small" aria-label="显示定时通知" checked={showRoutineNotifications} onChange={v=>{setShowRoutineNotifications(v);setPage(1);}}/><span>显示定时通知</span></Space>}
        {supportsDraftFilter && <Space size={6}><Switch size="small" aria-label="显示草稿保存" checked={showDraftSaves} onChange={v=>{setShowDraftSaves(v);setPage(1);}}/><span>显示草稿保存</span></Space>}
      </Space>
      <Space wrap>
        <Button onClick={state.reload} loading={state.loading}>刷新</Button>
        {state.data?.can_export && <Button onClick={()=>void exportCsv()}>导出 CSV</Button>}
      </Space>
    </div>
    {error && <Alert type="error" title={error}/>}
    {state.error && state.data && <Alert type="warning" title={state.error.message}/>}
    {!state.data ? <ResourceState error={state.error} reload={state.reload}/> : <Table
      size="small" rowKey="id" dataSource={state.data.items} scroll={{x:880}}
      locale={{emptyText:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无操作记录"/>}}
      pagination={{current:page,pageSize:20,total:state.data.total,showSizeChanger:false,onChange:setPage}}
      expandable={{expandedRowRender:row=><AuditDetail row={row}/>}}
      columns={[
        {title:"时间",dataIndex:"created_at",width:155,render:formatDateTime},
        {title:"业务对象",dataIndex:"label",render:(v:string)=>displayAuditLabel(v)},
        {title:"操作",dataIndex:"action",render:(v:string)=>displayAuditAction(v)},
        {title:"操作人",dataIndex:"actor_name"},{title:"归属人",dataIndex:"owner_name",render:v=>v || "—"},
        {title:"身份",dataIndex:"acting_mode",render:(v:string)=>modes[v] ?? "历史未记录"},
        {title:"渠道",dataIndex:"channel",render:(v:string)=>channels[v] ?? "历史未记录"},
      ]}
    />}
  </Space>;
}

export function OperationTimeline({projectId,objectType,objectId}:{projectId?:number;objectType?:string;objectId?:number}){
  return <Collapse items={[{key:"history",label:"操作留痕",children:<BusinessAudit source={objectType ? "OBJECT" : "PROJECT"} projectId={projectId} objectType={objectType} objectId={objectId}/>}]}/>;
}
