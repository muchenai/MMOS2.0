import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Button, Flex, Input, Modal, Select, Table, Tag, Tooltip, Typography, type TableColumnsType } from "antd";
import { api, ApiError, type Schema } from "../api";
import { useResource } from "../useResource";
import { ResourceState } from "../ResourceState";
import { ProjectPersonProfile } from "./ProjectPersonProfile";
import { ProjectExternalPeopleTools } from "../../external-people/ProjectExternalPeopleTools";
import { ProjectTrainingAssessmentDialog } from "../../hr/ProjectTrainingPanel";
import { ProjectTrainingPolicy } from "../../hr/ProjectTrainingPolicy";
import { PersonnelMarkers } from '../PersonnelMarkers';
import { ProjectPersonnelDetails } from '../ProjectPersonnelDetails';
import { trainingStageLabels, anomalyLabels, formatWorkTypes, workTypeLabel } from '../personnelPresentation';
import { ProjectCandidatesSection } from "./ProjectCandidatesSection";

type Person = Schema["ProjectPersonnelOut"] & { special_plan?: string | null };
const identityColumns: TableColumnsType<Person> = [
  { title: "姓名 / 人员编号", key: "identity", width: 152, render: (_, row) => <div className="roster-identity">
    <strong>{row.name}</strong><small>{row.employee_no || "—"}</small>
  </div> },
  { title: "公司职位", dataIndex: "position", width: 120, render: (value: string) => value || "—" },
];
const ROLE_DISPLAY_LABELS: Record<string, string> = {
  MEMBER: "项目成员",
  ANNOTATOR: "标注员",
  QC: "质检员",
  TRIAL_PARTICIPANT: "试标人员",
};

function formatProjectRoles(roles?: string[]): string {
  if (!roles?.length) return "—";
  return roles.map((role) => ROLE_DISPLAY_LABELS[role] ?? role).join("、");
}

const configuredColumns: TableColumnsType<Person> = [
  ...identityColumns,
  { title: "项目角色", dataIndex: "roles", width: 140, render: (roles: string[]) => formatProjectRoles(roles) },
  { title: "来源", dataIndex: "sources", width: 160, render: (sources?: string[]) => <Flex wrap gap={8}>{sources?.filter(source => source !== "产出同步").map(source => <span key={source}>{source}</span>)}</Flex> },
];
const employmentColors: Record<string,string> = { "全职": "blue", "线上实习生": "cyan", "线下实习生": "purple" };

function RosterCost({ person }: { person: Person }) {
  const label = person.monthly_cost_label;
  if (!label?.label) return label?.pending ? "待补标签" : "—";
  const cost = person.roster_cost;
  if (!cost) return label.label;
  const price = cost.daily_rate == null ? "当月日成本待配置" : cost.daily_rate + " 元/人天";
  return <Tooltip trigger={["hover", "focus", "click"]} title={cost.month.slice(0,7) + " · " + price}>
    <button type="button" style={{ background: "none", border: 0, padding: 0, font: "inherit", color: "inherit", cursor: "help", textDecoration: "underline dashed", textUnderlineOffset: 4 }}>{label.label}</button>
  </Tooltip>;
}

const outputColumns: TableColumnsType<Person> = [
  ...identityColumns,
  { title: '培训 / 入职', key: 'markers', width: 240, render: (_, row) => <PersonnelMarkers row={{ training_stage: row.training_stage, onboarding_anomalies: row.onboarding_anomalies, special_plans: [] }} /> },
  { title: "人员身份", key: "identity-status", width: 94, render: (_, row) => <div className="roster-stack">
    <span>{row.member_type === "EXTERNAL" ? "外部" : "内部"}{row.current_member && row.roster_is_part_time && " · 兼职"}</span>
    {row.member_type === "EXTERNAL" && (row.identity_status === "UNVERIFIED"
      ? <span><Tag color="orange">未核实</Tag></span>
      : row.identity_status === "VERIFIED" && <small>已核实</small>)}
  </div> },
  { title: "特殊计划", key: "special_plan", width: 124, render: (_, row) =>
    row.special_plans?.length ? row.special_plans.map(plan => <Tag key={plan}>{plan}</Tag>) : row.special_plan && row.special_plan !== "无" ? <Tag>{row.special_plan}</Tag> : row.special_plan || "—" },
  { title: "项目角色", dataIndex: "roles", width: 120, render: (roles: string[]) => formatProjectRoles(roles) },
  { title: "工作类型", dataIndex: "work_types", width: 130, render: (types?: string[]) => formatWorkTypes(types) },
  { title: "来源", dataIndex: "sources", width: 148, render: (values?: string[]) => values?.join("、") || "—" },
  { title: "关系状态", dataIndex: "relation_review_state", width: 110, render: (value?: string) => value === "PENDING_REVIEW" ? <Tag color="orange">待核对</Tag> : value === "HISTORICAL" ? <Tag>历史关系</Tag> : "正常" },
  {
    title: "参与日期（首次 / 最近）",
    key: "dates",
    width: 196,
    onHeaderCell: () => ({ style: { whiteSpace: "nowrap", minWidth: 196 } }),
    render: (_, row) => <div className="roster-stack roster-dates">
      <span>{row.first_work_date || "—"}</span><small>{row.last_work_date || "—"}</small>
    </div>,
  },
];

function PersonnelSection({ title, rows, columns, actions, width, filters, className }: { title: string; rows: Person[]; columns: TableColumnsType<Person>; actions?: ReactNode; width: number; filters?: ReactNode; className?: string }) {
  return <Flex vertical gap={12} role="group" aria-label={title} className={className}>
    <Flex align="center" justify="space-between" wrap gap={12}>
      <Flex align="center" gap={8}>
        <Typography.Title level={5} style={{ margin: 0 }}>{title}</Typography.Title>
        <Typography.Text type="secondary">{rows.length} 人</Typography.Text>
      </Flex>
      {actions}
    </Flex>
    {filters}
    <Table<Person> className="project-roster-table" rowKey="key" size="small" dataSource={rows} columns={columns}
      scroll={{ x: width }} locale={{ emptyText: `暂无${title}` }}
      pagination={{ defaultPageSize: 10, pageSizeOptions: [10, 20, 50], showSizeChanger: true, hideOnSinglePage: rows.length <= 10, showTotal: total => `共 ${total} 人` }} />
  </Flex>;
}

export function ProjectPersonnel({ projectId, onDenied, configuredActions, navigate }: { projectId: number; onDenied: (error: Error) => void; configuredActions?: ReactNode; navigate?: (path: string) => void }) {
  const [search, setSearch] = useState("");
  const [memberType, setMemberType] = useState("ALL");
  const [trainingStage, setTrainingStage] = useState<string>();
  const [anomaly, setAnomaly] = useState<string>();
  const [specialPlan, setSpecialPlan] = useState<string>();
  const [workType, setWorkType] = useState<string>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [selectedKey, selectMember] = useState<string>();
  const [historySearch, setHistorySearch] = useState("");
  const [historyMemberType, setHistoryMemberType] = useState("ALL");
  const [trainingCandidateId, setTrainingCandidateId] = useState<number>();
  const [participationPerson, setParticipationPerson] = useState<Person>();
  const state = useResource(useCallback((signal: AbortSignal) => api.projectPersonnel(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const configured = state.data.filter(person => person.sources?.includes("职责配置"));
  const matches = (person: Person) => (memberType === "ALL" || (memberType === "PART_TIME" ? person.roster_is_part_time : person.member_type === memberType))
    && (!trainingStage || person.training_stage === trainingStage)
    && (!anomaly || person.onboarding_anomalies?.includes(anomaly))
    && (!specialPlan || person.special_plans?.includes(specialPlan))
    && (!workType || person.work_types?.some(type => workTypeLabel(type) === workType))
    && `${person.employee_no} ${person.name}`.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase());
  const current = state.data.filter(person => person.current_member && matches(person));
  const selected: Person | undefined = current.find(person => person.key === selectedKey);
  const currentColumns: TableColumnsType<Person> = [
    { ...identityColumns[0], render: (_, person) => <div className="roster-identity">
      <Button type="link" style={{ padding: 0, height: "auto", alignSelf: "flex-start" }}
        onClick={() => selectMember(person.key)}>{person.name}</Button>
      <small>{person.employee_no || "—"}</small>
    </div> },
    { title: "用工类型", key: "employment", width: 122, render: (_, row) => {
      const type = row.roster_employment_type;
      return type && employmentColors[type] ? <Tag color={employmentColors[type]}>{type}</Tag> : type || "—";
    } },
    { title: "人员成本", key: "cost", width: 130, render: (_, row) => <RosterCost person={row} /> },
    ...outputColumns.slice(2),
  ];
  const past = state.data.filter(person => !person.current_member && person.sources?.some(source => ["产出同步", "项目成员", "候选人培训"].includes(source)));
  const historyRows = past.filter(person => (historyMemberType === "ALL" || person.member_type === historyMemberType)
    && `${person.employee_no} ${person.name}`.toLocaleLowerCase().includes(historySearch.trim().toLocaleLowerCase()));
  const withDetail = (columns: TableColumnsType<Person>): TableColumnsType<Person> => columns.map(column =>
    column.key === "identity" ? { ...column, render: (_, row) => <div className="roster-identity">
      <Button type="link" style={{ padding: 0, height: "auto", alignSelf: "flex-start" }} onClick={() => setParticipationPerson(row)}>{row.name}</Button><small>{row.employee_no || "—"}</small>
    </div> } : column);
  return <>
    <Flex vertical className="project-personnel-layout" gap={16}>
    <PersonnelSection className="project-personnel-current" title="在项人员" rows={current} columns={[...currentColumns, {
      title: "操作",
      key: "training",
      width: 160,
      fixed: "right",
      onHeaderCell: () => ({ style: { whiteSpace: "nowrap", minWidth: 120 } }),
      render: (_, row) => <Flex wrap><Button type="link" onClick={() => setParticipationPerson(row)}>参与记录</Button>{row.can_assess_training && row.candidate_id && <Button type="link" onClick={() => setTrainingCandidateId(row.candidate_id!)}>培训评定</Button>}</Flex>,
    }]} width={1730} actions={<Flex wrap gap={8}>
      <ProjectTrainingPolicy projectId={projectId} />
      <Button onClick={() => setHistoryOpen(true)}>查看历史参与人员（{past.length}）</Button>
      {navigate && <ProjectExternalPeopleTools projectId={projectId} onDenied={onDenied} onApplied={state.reload} />}
    </Flex>} filters={<Flex wrap gap={12}>
      <Input aria-label="搜索项目成员" placeholder="搜索人员编号或姓名" allowClear value={search} onChange={event => setSearch(event.target.value)} style={{ maxWidth: 300 }} />
      <Select id={`project-personnel-type-${projectId}`} aria-label="人员性质" value={memberType} onChange={setMemberType} style={{ width: 140 }} options={[{ value: "ALL", label: "全部人员" }, { value: "INTERNAL", label: "内部人员" }, { value: "EXTERNAL", label: "外部人员" }, { value: "PART_TIME", label: "兼职" }]} />
      <Select aria-label="培训阶段" allowClear placeholder="全部培训阶段" style={{ width: 160 }} value={trainingStage} onChange={setTrainingStage} options={Object.entries(trainingStageLabels).map(([value, label]) => ({ value, label }))} />
      <Select aria-label="入职异常" allowClear placeholder="全部入职异常" style={{ width: 170 }} value={anomaly} onChange={setAnomaly} options={Object.entries(anomalyLabels).map(([value, label]) => ({ value, label }))} />
      <Select aria-label="特殊计划" allowClear placeholder="全部特殊计划" style={{ width: 160 }} value={specialPlan} onChange={setSpecialPlan} options={[...new Set(state.data.flatMap(row => row.special_plans ?? []))].map(value => ({ value, label: value }))} />
      <Select aria-label="工作类型" allowClear placeholder="全部工作类型" style={{ width: 160 }} value={workType} onChange={setWorkType} options={[...new Set(state.data.flatMap(row => (row.work_types ?? []).map(workTypeLabel)).filter(Boolean))].map(value => ({ value, label: value }))} />
    </Flex>} />
    <PersonnelSection className="project-personnel-config" title="项目管理人员" rows={configured} columns={withDetail(configuredColumns)} actions={configuredActions} width={572} />
    <ProjectCandidatesSection projectId={projectId} onTrainingSaved={state.reload} navigate={navigate} />
    </Flex>
    <Modal title={selected ? `${selected.name} · 项目人员详情` : "项目人员详情"} open={Boolean(selected)} width={1020} centered styles={{ body: { maxHeight: "min(72vh, 760px)", overflow: "auto" } }}
      footer={null} destroyOnHidden onCancel={() => selectMember(undefined)}>
      {selected && <ProjectPersonProfile key={selected.key} projectId={projectId} member={selected} />}
    </Modal>
    <Modal title={`历史参与人员（${past.length}）`} open={historyOpen} width={1100} footer={null} destroyOnHidden onCancel={() => setHistoryOpen(false)}>
      <Flex vertical gap={12}>
        <Flex wrap gap={12}>
          <Input aria-label="搜索历史参与人员" placeholder="搜索人员编号或姓名" allowClear value={historySearch} onChange={event => setHistorySearch(event.target.value)} style={{ maxWidth: 300 }} />
          <Select aria-label="历史人员性质" value={historyMemberType} onChange={setHistoryMemberType} style={{ width: 140 }} options={[{ value: "ALL", label: "全部人员" }, { value: "INTERNAL", label: "内部人员" }, { value: "EXTERNAL", label: "外部人员" }]} />
        </Flex>
        <Table<Person> className="project-roster-table" rowKey="key" size="small" dataSource={historyRows} columns={withDetail(outputColumns)}
          scroll={{ x: 1500 }} locale={{ emptyText: "暂无历史参与人员" }}
          pagination={{ defaultPageSize: 10, pageSizeOptions: [10, 20, 50], showSizeChanger: true, hideOnSinglePage: historyRows.length <= 10, showTotal: total => `共 ${total} 人` }} />
      </Flex>
    </Modal>
    {trainingCandidateId !== undefined && <ProjectTrainingAssessmentDialog candidateId={trainingCandidateId} navigate={navigate} close={() => setTrainingCandidateId(undefined)} saved={() => { setTrainingCandidateId(undefined); state.reload(); }} />}
    {participationPerson && <ProjectPersonnelDetails projectId={projectId} row={participationPerson} fromProject close={() => setParticipationPerson(undefined)} navigate={navigate} />}
  </>;
}
