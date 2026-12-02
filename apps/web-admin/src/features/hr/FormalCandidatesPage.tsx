import { useCallback, useState } from "react";
import { EntityListPage } from "@mmos/ui";
import { Alert, Button, Collapse, Descriptions, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Typography } from "antd";
import { CandidateArrivals, CandidateCheckouts, TrainingCheckoutCode } from "./CandidateActivities";
import { useMutation, useResource } from "../projects/useResource";
import { CandidateSyncDialog, type CandidateSyncPermissions } from "./CandidateSyncDialog";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { hrApi, type CandidateDetail, type CandidateQuery } from "./api";
import { candidateIssue, candidateTrainingPhase, formatSourceTime } from "./candidateSourceLabels";
import "./formal-candidates.css";

const candidateStickyLayers = [":scope > .erp-page-header"] as const;

const queryFields = [
  ["role", "应聘岗位"], ["work_location", "工作地点"],
  ["project", "需求项目"], ["recruiter", "招聘联络人"],
] as const;
const firstDayOptions = [
  { value: "pending", label: "待评定" }, { value: "training", label: "培训中" },
  { value: "passed", label: "通过" }, { value: "eliminated", label: "淘汰" },
];
const resultOptions = [
  { value: "pending", label: "待评定" }, { value: "passed", label: "通过" },
  { value: "eliminated", label: "淘汰" },
];
const sourceFields = [
  ["name", "姓名"], ["recruitment_number", "招聘编号"], ["arrival_date", "人员到岗日期"],
  ["role", "应聘岗位"], ["work_location", "工作地点"], ["project", "需求项目"],
  ["department", "部门"], ["recruiter", "招聘联络人"], ["first_day_status", "第一天状态"],
  ["training_result", "培训结果评定"], ["legacy_employee_no", "来源旧员工编号"],
] as const;

function trainingResult(row: Pick<CandidateDetail,
  "training_flow" | "project_training" | "day_one_outcome" | "day_two_outcome"
  | "onboarding_link_issue" | "training_result" | "source_training_result">) {
  if (row.training_flow === "project_v1") {
    const state = row.project_training?.state;
    if (state === "training") return "培训中";
    if (state === "passed") return "通过";
    if (state === "eliminated") return "淘汰";
    return "待项目签退";
  }
  if (row.training_result) {
    return ({
      通过: "旧版培训通过（历史）",
      淘汰: "旧版培训淘汰（历史）",
      培训储备: "培训储备（历史）",
    } as Record<string, string>)[row.training_result] ?? row.training_result;
  }
  if (row.source_training_result) return `${row.source_training_result.includes("培训储备") ? "培训储备（历史来源）" : row.source_training_result} · 来源`;
  if (row.day_one_outcome === "eliminated" && !row.day_two_outcome) return "旧版首日淘汰（历史）";
  if (row.day_two_outcome === "passed" && row.onboarding_link_issue) return "旧版通过 · 入职待核对（历史）";
  if (row.day_two_outcome === "reserve") return "培训储备（历史）";
  if (row.day_two_outcome === "passed") return "旧版培训通过（历史）";
  if (row.day_two_outcome === "eliminated") return "旧版培训淘汰（历史）";
  return "待项目签退";
}

function textOrDash(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? value.map(textOrDash).join("、") : "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

type CandidateRow = Awaited<ReturnType<typeof hrApi.candidatePage>>["items"][number];

function rowAction(row: CandidateRow) {
  const canAssess = row.training_flow === "project_v1" && row.can_edit && candidateTrainingPhase(row) !== "评定结果";
  const canCorrectHistory = row.can_correct && Boolean(row.day_two_outcome || row.day_one_outcome === "eliminated");
  const canIssueLink = row.can_issue_material_link && !row.material_intake_id;
  const canVerify = !row.formal && row.can_verify_number && row.recruitment_number && row.day_two_outcome === "passed" &&
    (!row.has_onboarding || row.onboarding_link_issue);
  return canAssess || canCorrectHistory || row.can_assign_scope || row.can_retry_training_link || canVerify || canIssueLink ? "办理" : "查看";
}

export function FormalCandidatesPage({ syncPermissions, navigate }: {
  syncPermissions: CandidateSyncPermissions;
  navigate?: (path: string) => void;
}) {
  const initialSearch = new URLSearchParams(window.location.search).get("recruitment_number")?.trim();
  const [form] = Form.useForm<CandidateQuery>();
  const [query, setQuery] = useState<CandidateQuery>({ q: initialSearch, page: 1, page_size: 20 });
  const [detailId, setDetailId] = useState<number>();
  const [detailOpen, setDetailOpen] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [tab, setTab] = useState("candidates");
  const load = useCallback((signal: AbortSignal) => hrApi.candidatePage(query, signal), [query]);
  const records = useResource(load, {
    refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true,
  });
  const canUseSync = Object.values(syncPermissions).some(Boolean);

  function returnToRow() {
    const target = document.getElementById(`candidate-action-${detailId}`) ?? document.getElementById("candidate-search-button");
    setDetailId(undefined);
    target?.focus({ preventScroll: true });
  }

  function resetFilters() {
    form.resetFields();
    form.setFieldsValue({
      q: undefined,
      role: undefined,
      work_location: undefined,
      project: undefined,
      recruiter: undefined,
      first_day: undefined,
      result: undefined,
    });
    setQuery({ page: 1, page_size: query.page_size });
  }

  return <EntityListPage
    title="候选人库"
    className="erp-sticky-list formal-candidates-page"
    stickyLayers={candidateStickyLayers}
    actions={<Space wrap>
      <TrainingCheckoutCode />
      {canUseSync && <Button onClick={() => setSyncOpen(true)}>同步任务</Button>}
    </Space>}
  >
    <Tabs className="formal-candidates-tabs" activeKey={tab} onChange={setTab} items={[
      { key: "candidates", label: "候选人" }, { key: "arrivals", label: "应到名单" },
      { key: "unsigned", label: "未签退跟进" }, { key: "checkouts", label: "已签退人员" },
    ]} />
    {tab === "candidates" && <>
    <Form<CandidateQuery>
      form={form}
      className="formal-candidates-filter-form"
      layout="vertical"
      initialValues={{ q: initialSearch }}
      onFinish={values => {
        const fields = Object.fromEntries(queryFields.map(([key]) => [key, values[key]?.trim()]));
        setQuery({ ...values, ...fields, q: values.q?.trim(), page: 1, page_size: query.page_size });
      }}
    >
      <section className="formal-candidates-filter-card" aria-label="筛选条件">
        <div className="formal-candidates-filter-grid">
          <Form.Item name="q" label="搜索">
            <Input placeholder="姓名、员工编号或招聘编号" maxLength={128} allowClear />
          </Form.Item>
          {queryFields.map(([key, label]) => <Form.Item key={key} name={key} label={label}>
            <Input placeholder={label} maxLength={240} allowClear />
          </Form.Item>)}
          <Form.Item name="first_day" label="第一天状态">
            <Select allowClear placeholder="全部状态" options={firstDayOptions} />
          </Form.Item>
          <Form.Item name="result" label="培训结果评定">
            <Select allowClear placeholder="全部结果" options={resultOptions} />
          </Form.Item>
          <div className="formal-candidates-filter-actions">
            <Button id="candidate-search-button" type="primary" htmlType="submit" aria-label="查询候选人">查询</Button>
            <Button onClick={resetFilters}>重置</Button>
            <Button onClick={records.reload}>刷新</Button>
          </div>
        </div>
      </section>
    </Form>
    {records.error && <Alert type="error" title={records.error.message} style={{ marginBottom: 12 }} />}
    <Table rowKey="id" sticky loading={records.loading} dataSource={records.data?.items ?? []} scroll={{ x: 1210 }}
      pagination={{
        current: query.page, pageSize: query.page_size, total: records.data?.total ?? 0,
        showSizeChanger: true, onChange: (page, page_size) => setQuery({ ...query, page, page_size }),
      }}
      columns={[
        { title: "员工编号", dataIndex: "employee_no", width: 136, render: textOrDash },
        { title: "招聘编号", dataIndex: "recruitment_number", width: 148, render: textOrDash },
        { title: "姓名", dataIndex: "name", width: 118, render: (value, row) => {
          const label = value || "姓名待核对";
          return navigate ? <Button type="link" style={{ padding: 0, height: "auto" }}
            aria-label={`查看候选人详情 ${label}`} onClick={() => navigate(`/hr/candidates/${row.id}`)}>{label}</Button> : label;
        } },
        { title: "应聘岗位", dataIndex: "role", width: 150, ellipsis: true, render: textOrDash },
        { title: "工作地点", dataIndex: "work_location", width: 128, ellipsis: true, render: textOrDash },
        { title: "需求项目", dataIndex: "project", width: 190, render: (value, row) => {
          const confirmed = row.training_project_name || row.training_department_name;
          if (confirmed && confirmed !== value) {
            return <Space orientation="vertical" size={0}>
              <span>{confirmed}</span>
              {value && <Typography.Text type="secondary" style={{ fontSize: 12 }}>来源：{textOrDash(value)}</Typography.Text>}
            </Space>;
          }
          return textOrDash(confirmed ?? value);
        } },
        { title: "招聘联络人", dataIndex: "recruiter", width: 108, render: textOrDash },
        { title: "第一天状态", dataIndex: "first_day_status", width: 112, render: value => value ?? "待评定" },
        { title: "培训结果评定", key: "training", width: 126, render: (_, row) => trainingResult(row) },
        { title: "操作", key: "actions", width: 84, fixed: "right", render: (_, row) => {
          const label = rowAction(row);
          return <Button type="link" id={`candidate-action-${row.id}`} aria-label={`${label} ${row.name || "姓名待核对"}`}
            style={{ padding: 0, height: "auto", cursor: "pointer" }}
            onClick={() => { setDetailId(row.id); setDetailOpen(true); }}>{label}</Button>;
        } },
      ]}
    />
    </>}
    {(tab === "arrivals" || tab === "unsigned") && <CandidateArrivals key={tab} unsigned={tab === "unsigned"} navigate={navigate} />}
    {tab === "checkouts" && <CandidateCheckouts navigate={navigate} />}
    {detailId !== undefined && <CandidateDialog key={detailId} id={detailId} open={detailOpen}
      onClose={() => setDetailOpen(false)} afterClose={returnToRow} refresh={records.reload} />}
    {syncOpen && canUseSync && <CandidateSyncDialog permissions={syncPermissions} close={() => setSyncOpen(false)} refreshCandidates={records.reload} />}
  </EntityListPage>;
}

function CandidateDialog({ id, open, onClose, afterClose, refresh }: {
  id: number; open: boolean; onClose: () => void; afterClose: () => void; refresh: () => void;
}) {
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [assignScope, setAssignScope] = useState(false);
  const [material, setMaterial] = useState(false);
  const [link, setLink] = useState<string>();
  const load = useCallback((signal: AbortSignal) => hrApi.candidateDetail(id, signal), [id]);
  const record = useResource(load, { refreshOnPermissionsChanged: true });
  const mutation = useMutation(record.deny);
  const candidate = record.data;
  const saved = () => { refresh(); onClose(); };
  const busy = trainingBusy || mutation.pending;
  const title = candidate ? <Space wrap><span>{candidate.name || "姓名待核对"}</span>
    <Typography.Text type="secondary">招聘编号 {textOrDash(candidate.recruitment_number)}</Typography.Text>
  </Space> : "候选人详情";

  return <Modal open={open} centered width={700} title={title} afterClose={afterClose} loading={record.loading}
    onCancel={() => { if (!busy) onClose(); }} footer={null}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}>
    {record.error && <Alert type="error" title={record.error.message} />}
    {candidate && <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <CandidateTrainingPanel row={candidate} busy={trainingBusy} setBusy={setTrainingBusy}
        loading={mutation.pending} saved={saved} />
      <Descriptions size="small" column={2} items={[
        { key: "employee", label: "当前员工编号", children: candidate.employee_no ?? "待核验或发号" },
        { key: "effective", label: "当前第一天状态", children: candidate.first_day_status ?? "待评定" },
        { key: "result", label: "当前培训结果", children: trainingResult(candidate) },
        ...(candidate.training_project_name || candidate.training_department_name ? [{
          key: "scope",
          label: "当前培训归属",
          children: candidate.training_project_name || candidate.training_department_name,
        }] : []),
      ]} />
      {candidate.source_issues.length > 0 && <div style={{ background: "#fff7e6", border: "1px solid #ffd591", borderRadius: 8, padding: "10px 12px" }}>
        <Typography.Text style={{ fontSize: 12, color: "#ad4e00" }}>待核对事项（{candidate.source_issues.length}）</Typography.Text>
        <div style={{ marginTop: 8 }}><Space wrap>
          {candidate.source_issues.map(issue => <Tag key={issue} color="orange">{candidateIssue(issue)}</Tag>)}
        </Space></div>
      </div>}
      <Space wrap>
        {candidate.can_assign_scope && <Button disabled={busy} onClick={() => setAssignScope(true)}>核对培训归属</Button>}
        {candidate.material_intake_id && <Button disabled={busy} onClick={() => setMaterial(true)}>查看入职资料</Button>}
        {candidate.can_issue_material_link && !candidate.material_intake_id && <Button disabled={trainingBusy} loading={mutation.pending}
          onClick={() => void mutation.run(() => hrApi.issueOnboardingMaterialsLink(id),
            receipt => { setLink(new URL(receipt.path, window.location.origin).href); refresh(); })}>生成入职资料链接</Button>}
      </Space>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {link && candidate.can_issue_material_link && <Typography.Paragraph copyable>{link}</Typography.Paragraph>}
      <Collapse size="small" items={[{ key: "source", label: "最近一次成功读取的来源资料", children:
        <Descriptions column={2} size="small" items={[
        { key: "read", label: "读取时间", children: formatSourceTime(candidate.last_source_read_at) },
        { key: "sourceType", label: "来源", children: candidate.formal ? "飞书候选人库" : "历史副本" },
        { key: "sourceId", label: "来源记录", children: candidate.source_record_id },
        { key: "mapping", label: "映射版本", children: candidate.mapping_version ?? "—" },
        { key: "numberTime", label: "最近编号核验", children: formatSourceTime(candidate.number_verified_at) },
        ...sourceFields.map(([key, label]) => ({
          key, label, children: textOrDash(candidate.source?.[key]),
        })),
      ]} /> }]} />
      {assignScope && candidate.can_assign_scope && <TrainingScopeDialog candidate={candidate}
        expectedVersion={candidate.training_scope_version}
        close={() => setAssignScope(false)} saved={() => { setAssignScope(false); saved(); }} />}
      {material && candidate.material_intake_id && <SubmittedMaterialDialog
        intakeId={candidate.material_intake_id} close={() => setMaterial(false)} onSaved={saved} />}
    </Space>}
  </Modal>;
}
