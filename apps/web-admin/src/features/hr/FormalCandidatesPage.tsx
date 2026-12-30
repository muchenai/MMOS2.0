import { useCallback, useEffect, useRef, useState } from "react";
import { CopyOutlined } from "@ant-design/icons";
import { ClampedCellText, EntityListPage } from "@mmos/ui";
import { Alert, Badge, Button, Collapse, DatePicker, Descriptions, Empty, Form, Input, message, Modal, Select, Space, Table, Tabs, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ResourceState } from "../projects/ResourceState";
import { CandidateArrivals, CandidateCheckouts, TrainingCheckoutCode } from "./CandidateActivities";
import { useMutation, useResource } from "../projects/useResource";
import { CandidateSyncDialog, type CandidateSyncPermissions } from "./CandidateSyncDialog";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { hrApi, type CandidateQuery } from "./api";
import { projectTrainingApi } from "./projectTrainingApi";
import {
  candidateIssue,
  candidateTrainingPhase,
  candidateTrainingResult,
  formatSourceTime,
  needsTrainingScopeVerification,
} from "./candidateSourceLabels";
import { readableSourceValue } from "./personnelSourceValues";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import "./formal-candidates.css";

const candidateStickyLayers = [] as const;

const queryFields = [
  ["role", "应聘岗位"], ["work_location", "工作地点"],
  ["project", "需求项目"], ["recruiter", "招聘联络人"],
] as const;
const trainingStatusOptions = [
  { value: "pending", label: "待确定" },
  { value: "training", label: "培训中" },
  { value: "pre_abandoned", label: "岗前培训中放弃" },
  { value: "abandoned", label: "放弃到岗-未签到/失联" },
  { value: "passed", label: "通过" },
  { value: "eliminated", label: "淘汰" },
];
const sourceFields = [
  ["name", "姓名"], ["recruitment_number", "招聘编号"], ["arrival_date", "人员到岗日期"],
  ["role", "应聘岗位"], ["work_location", "工作地点"], ["project", "需求项目"],
  ["department", "部门"], ["recruiter", "招聘联络人"], ["first_day_status", "第一天状态"],
  ["training_result", "培训结果评定"], ["legacy_employee_no", "来源旧员工编号"],
] as const;

function textOrDash(value: unknown): string {
  return readableSourceValue(value) ?? "—";
}

type CandidateRow = Awaited<ReturnType<typeof hrApi.candidatePage>>["items"][number];

function isProjectTrainingOverdue(row: Pick<CandidateRow, "training_flow" | "project_training">) {
  return Boolean(row.training_flow === "project_v1" && row.project_training?.state === "training" && row.project_training.overdue);
}

type PendingAction = {
  key: "assess" | "assign_scope" | "retry_link" | "verify" | "correct" | "issue_material_link";
  shortLabel: string;
  hint: string;
};

type CandidateActionTarget = Parameters<typeof candidateTrainingPhase>[0] &
  Pick<
    CandidateRow,
    | "can_edit"
    | "can_assign_scope"
    | "can_verify_number"
    | "onboarding_link_issue"
    | "can_correct"
    | "can_issue_material_link"
    | "material_intake_id"
    | "source_issues"
    | "training_project_id"
    | "training_department_id"
  >;

function candidatePendingActions(row: CandidateActionTarget): PendingAction[] {
  const items: PendingAction[] = [];
  if (row.training_flow === "project_v1" && row.can_edit && candidateTrainingPhase(row) !== "评定结果") {
    items.push({ key: "assess", shortLabel: "待培训评定", hint: "请完成下方逐日培训评定" });
  }
  if (row.can_assign_scope && needsTrainingScopeVerification(row)) {
    items.push({ key: "assign_scope", shortLabel: "待核对归属", hint: "缺少已匹配培训归属，请先核对培训项目或部门" });
  }
  if (row.can_retry_training_link) {
    items.push({ key: "retry_link", shortLabel: "待重试关联", hint: "培训通过后入职清单关联异常，请点击「重试入职关联」" });
  }
  if (
    !row.formal &&
    row.can_verify_number &&
    row.recruitment_number &&
    row.day_two_outcome === "passed" &&
    (!row.has_onboarding || row.onboarding_link_issue)
  ) {
    items.push({ key: "verify", shortLabel: "待核验编号", hint: "请核验招聘编号以推进后续入职流程" });
  }
  if (row.can_correct && Boolean(row.day_two_outcome || row.day_one_outcome === "eliminated")) {
    items.push({ key: "correct", shortLabel: "可更正结果", hint: "如需调整已评定历史结果，可使用更正操作" });
  }
  if (row.can_issue_material_link && !row.material_intake_id) {
    items.push({
      key: "issue_material_link",
      shortLabel: "待发资料链接",
      hint: "候选人尚未提交入职资料，可生成链接发送给候选人填写",
    });
  }
  return items;
}

type CandidateFilterValues = CandidateQuery & { arrival_range?: [Dayjs | null, Dayjs | null] | null };
type CandidateTab = "candidates" | "arrivals" | "unsigned" | "checkouts";
type CandidatesPageState = {
  tab: CandidateTab;
  query: CandidateQuery;
  arrivalsDay: string;
  unsignedDay: string;
  checkoutsPage: number;
};

const CANDIDATE_TABS = new Set<CandidateTab>(["candidates", "arrivals", "unsigned", "checkouts"]);
const CANDIDATE_URL_PARAMS = ["recruitment_number"] as const;

function isIsoDateString(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && dayjs(value).isValid();
}

function defaultCandidatesState(): CandidatesPageState {
  const today = dayjs().format("YYYY-MM-DD");
  return {
    tab: "candidates",
    query: { page: 1, page_size: 20 },
    arrivalsDay: today,
    unsignedDay: today,
    checkoutsPage: 1,
  };
}

function normalizeCandidateQuery(raw: unknown): CandidateQuery {
  if (!raw || typeof raw !== "object") return { page: 1, page_size: 20 };
  const candidate = raw as CandidateQuery;
  const next: CandidateQuery = {
    page: typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
    page_size: typeof candidate.page_size === "number" && Number.isInteger(candidate.page_size) && candidate.page_size >= 1 ? candidate.page_size : 20,
  };
  if (typeof candidate.q === "string" && candidate.q) next.q = candidate.q;
  if (typeof candidate.role === "string" && candidate.role) next.role = candidate.role;
  if (typeof candidate.work_location === "string" && candidate.work_location) next.work_location = candidate.work_location;
  if (typeof candidate.project === "string" && candidate.project) next.project = candidate.project;
  if (typeof candidate.recruiter === "string" && candidate.recruiter) next.recruiter = candidate.recruiter;
  if (typeof candidate.first_day === "string" && candidate.first_day) next.first_day = candidate.first_day;
  if (typeof candidate.result === "string" && candidate.result) next.result = candidate.result;
  if (isIsoDateString(candidate.arrival_from)) next.arrival_from = candidate.arrival_from;
  if (isIsoDateString(candidate.arrival_to)) next.arrival_to = candidate.arrival_to;
  return next;
}

function normalizeCandidatesState(raw: unknown, fallback: CandidatesPageState): CandidatesPageState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<CandidatesPageState>;
  return {
    tab: typeof candidate.tab === "string" && CANDIDATE_TABS.has(candidate.tab as CandidateTab) ? (candidate.tab as CandidateTab) : fallback.tab,
    query: normalizeCandidateQuery(candidate.query),
    arrivalsDay: isIsoDateString(candidate.arrivalsDay) ? candidate.arrivalsDay : fallback.arrivalsDay,
    unsignedDay: isIsoDateString(candidate.unsignedDay) ? candidate.unsignedDay : fallback.unsignedDay,
    checkoutsPage: typeof candidate.checkoutsPage === "number" && Number.isInteger(candidate.checkoutsPage) && candidate.checkoutsPage >= 1 ? candidate.checkoutsPage : 1,
  };
}

function queryToFormValues(query: CandidateQuery): CandidateFilterValues {
  return {
    q: query.q,
    role: query.role,
    work_location: query.work_location,
    project: query.project,
    recruiter: query.recruiter,
    first_day: query.first_day,
    result: query.result,
    arrival_range:
      query.arrival_from || query.arrival_to
        ? [
            query.arrival_from ? dayjs(query.arrival_from) : null,
            query.arrival_to ? dayjs(query.arrival_to) : null,
          ]
        : undefined,
  };
}

function stripCandidateUrlParams() {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  let changed = false;
  for (const key of ["recruitment_number", "onboarding_id"]) {
    if (params.has(key)) {
      params.delete(key);
      changed = true;
    }
  }
  if (!changed) return;
  const nextSearch = params.toString();
  const nextUrl = window.location.pathname + (nextSearch ? `?${nextSearch}` : "") + window.location.hash;
  window.history.replaceState(window.history.state, "", nextUrl);
}

export function FormalCandidatesPage({ syncPermissions, navigate }: {
  syncPermissions: CandidateSyncPermissions;
  navigate?: (path: string) => void;
}) {
  const [defaultState] = useState<CandidatesPageState>(defaultCandidatesState);
  const [pageState, setPageState] = useUrlSyncedPersistedState<CandidatesPageState>({
    slotKey: "hr.candidates",
    defaultValue: defaultState,
    ownedParams: CANDIDATE_URL_PARAMS,
    hasExplicitUrl: (params) => Boolean(params.get("recruitment_number")?.trim()),
    readFromUrl: (params, fallback) => ({
      ...fallback,
      tab: "candidates",
      query: { q: params.get("recruitment_number")?.trim() || undefined, page: 1, page_size: 20 },
    }),
    writeToUrl: () => {},
    normalize: normalizeCandidatesState,
    mirrorUrl: false,
  });
  const [form] = Form.useForm<CandidateFilterValues>();
  const { tab, query, arrivalsDay, unsignedDay, checkoutsPage } = pageState;
  const [detailId, setDetailId] = useState<number>();
  const [detailOpen, setDetailOpen] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const [pendingCheckoutCount, setPendingCheckoutCount] = useState(0);
  const pendingCheckoutAbortRef = useRef<AbortController | null>(null);

  const refreshPendingCheckouts = useCallback(() => {
    pendingCheckoutAbortRef.current?.abort();
    const controller = new AbortController();
    pendingCheckoutAbortRef.current = controller;
    void projectTrainingApi
      .checkouts({ match_state: "pending", page: 1, page_size: 1 }, controller.signal, false)
      .then((data) => {
        if (!controller.signal.aborted && typeof data?.total === "number") {
          setPendingCheckoutCount(data.total);
        }
      })
      .catch(() => {
        // 无权限或请求失败静默忽略，绝不阻塞页面
      });
  }, []);

  useEffect(() => {
    refreshPendingCheckouts();
    return () => {
      pendingCheckoutAbortRef.current?.abort();
    };
  }, [refreshPendingCheckouts]);

  const openCheckoutsFromDialog = useCallback(() => {
    setDetailOpen(false);
    setPageState(prev => ({ ...prev, tab: "checkouts" }));
  }, [setPageState]);
  const load = useCallback((signal: AbortSignal) => hrApi.candidatePage(query, signal), [query]);
  const records = useResource(load, {
    refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true,
  });
  const handleClampCandidatesPage = useCallback((nextPage: number) => {
    setPageState(prev => (prev.query.page === nextPage ? prev : { ...prev, query: { ...prev.query, page: nextPage } }));
  }, [setPageState]);
  useClampPage(records.data?.total, query.page ?? 1, query.page_size ?? 20, handleClampCandidatesPage, tab === "candidates");

  const { reload: reloadCandidates } = records;
  useEffect(() => {
    if (tab !== "candidates") return;
    form.setFieldsValue(queryToFormValues(query));
    if (!records.data && !records.loading && !records.error) {
      reloadCandidates();
    }
  }, [form, tab, query, records.data, records.loading, records.error, reloadCandidates]);

  const canUseSync = Object.values(syncPermissions).some(Boolean);

  function returnToRow() {
    const target = document.getElementById(`candidate-action-${detailId}`) ?? document.getElementById("candidate-search-button");
    setDetailId(undefined);
    target?.focus({ preventScroll: true });
  }

  function resetFilters() {
    stripCandidateUrlParams();
    form.resetFields();
    form.setFieldsValue({
      q: undefined,
      role: undefined,
      work_location: undefined,
      project: undefined,
      recruiter: undefined,
      first_day: undefined,
      arrival_range: undefined,
      arrival_from: undefined,
      arrival_to: undefined,
    });
    setPageState(prev => ({ ...prev, query: { page: 1, page_size: prev.query.page_size ?? 20 } }));
  }

  function applyFilters(values: CandidateFilterValues) {
    const { arrival_range, ...rest } = values;
    const fields = Object.fromEntries(queryFields.map(([key]) => [key, rest[key]?.trim()]));
    setPageState(prev => ({
      ...prev,
      query: {
        ...rest,
        ...fields,
        q: rest.q?.trim(),
        arrival_from: arrival_range?.[0]?.format("YYYY-MM-DD"),
        arrival_to: arrival_range?.[1]?.format("YYYY-MM-DD"),
        page: 1,
        page_size: prev.query.page_size ?? 20,
      },
    }));
  }

  return <EntityListPage
    title="候选人库"
    showHeader={false}
    className="erp-sticky-list formal-candidates-page"
    stickyLayers={candidateStickyLayers}
  >
    <Tabs
      className="formal-candidates-tabs"
      activeKey={tab}
      onChange={nextTab => {
        if (CANDIDATE_TABS.has(nextTab as CandidateTab)) {
          setPageState(prev => ({ ...prev, tab: nextTab as CandidateTab }));
        }
      }}
      tabBarExtraContent={<Space wrap>
        <TrainingCheckoutCode />
        {canUseSync && <Button onClick={() => setSyncOpen(true)}>从飞书同步</Button>}
      </Space>}
      items={[
        { key: "candidates", label: "候选人" },
        { key: "arrivals", label: "应到名单" },
        { key: "unsigned", label: "未签退跟进" },
        {
          key: "checkouts",
          label: (
            <Space size={6} align="center">
              <span>签退记录与核对</span>
              {pendingCheckoutCount > 0 && (
                <Badge count={pendingCheckoutCount} size="small" color="#fa8c16" />
              )}
            </Space>
          ),
        },
      ]}
    />
    {tab === "candidates" && <>
    <Form<CandidateFilterValues>
      form={form}
      className="formal-candidates-filter-form"
      layout="vertical"
      initialValues={queryToFormValues(query)}
      onFinish={applyFilters}
      onValuesChange={(changed, allValues) => {
        if ("first_day" in changed || "arrival_range" in changed) {
          applyFilters(allValues);
        }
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
          <Form.Item name="arrival_range" label="到岗日期">
            <DatePicker.RangePicker allowEmpty={[true, true]} placeholder={["到岗日期起", "到岗日期止"]} />
          </Form.Item>
          <Form.Item name="first_day" label="培训进度与结果">
            <Select allowClear placeholder="全部状态" options={trainingStatusOptions} />
          </Form.Item>
          <div className="formal-candidates-filter-actions">
            <Button id="candidate-search-button" type="primary" htmlType="submit" aria-label="查询候选人">查询</Button>
            <Button onClick={resetFilters}>重置</Button>
            <Button onClick={records.reload}>刷新</Button>
          </div>
        </div>
      </section>
    </Form>
    {!records.data ? (
      <ResourceState error={records.error} reload={records.reload} />
    ) : (
      <>
        {records.error && <Alert type="error" title={records.error.message} style={{ marginBottom: 12 }} />}
        <Table rowKey="id" sticky loading={records.loading} dataSource={records.data.items} scroll={{ x: 1382 }}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的候选人" /> }}
      pagination={{
        current: query.page, pageSize: query.page_size, total: records.data?.total ?? 0,
        showSizeChanger: true,
        onChange: (page, page_size) => setPageState(prev => ({ ...prev, query: { ...prev.query, page, page_size } })),
      }}
      columns={[
        { title: "员工编号", dataIndex: "employee_no", width: 136, render: textOrDash },
        { title: "招聘编号", dataIndex: "recruitment_number", width: 148, render: textOrDash },
        { title: "姓名", dataIndex: "name", width: 156, render: (value, row) => {
          const label = value || "姓名待核对";
          return navigate ? <Button type="link" style={{ padding: 0, height: "auto", maxWidth: "100%", whiteSpace: "normal", textAlign: "left" }}
            aria-label={`查看候选人详情 ${label}`} onClick={() => navigate(`/hr/candidates/${row.id}`)}>{label}</Button> : label;
        } },
        { title: "应聘岗位", dataIndex: "role", width: 150, ellipsis: true, render: textOrDash },
        { title: "工作地点", dataIndex: "work_location", width: 128, ellipsis: true, render: textOrDash },
        { title: "需求项目", dataIndex: "project", width: 196, render: (value, row) => {
          const confirmed = row.training_project_name || row.training_department_name;
          if (confirmed && confirmed !== value) {
            return <div className="candidate-project-cell">
              <ClampedCellText text={confirmed} lines={1} />
              {value && (
                <ClampedCellText
                  text={`来源：${textOrDash(value)}`}
                  lines={2}
                  className="candidate-project-cell__source"
                />
              )}
            </div>;
          }
          return <ClampedCellText text={textOrDash(confirmed ?? value)} lines={2} />;
        } },
        { title: "招聘联络人", dataIndex: "recruiter", width: 108, render: textOrDash },
        { title: "到岗日期", dataIndex: "arrival_date", width: 112, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: textOrDash },
        { title: "培训进度与结果", key: "training", width: 176, render: (_, row) => {
          const status = candidateTrainingResult(row);
          const overdue = isProjectTrainingOverdue(row);
          const statusLine = overdue ? <Space size={6} wrap>
            <span>{status}</span>
            <Tag color="orange" style={{ marginInlineEnd: 0 }}>逾期未评定</Tag>
          </Space> : <span>{status}</span>;
          const materialNote = row.material_intake_id
            ? "已交入职资料"
            : row.can_issue_material_link
              ? "未交入职资料"
              : null;
          return materialNote ? <Space orientation="vertical" size={0}>
            {statusLine}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{materialNote}</Typography.Text>
          </Space> : statusLine;
        } },
        { title: "操作", key: "actions", width: 112, fixed: "right", render: (_, row) => {
          const pending = candidatePendingActions(row);
          const label = pending.length > 0 ? "办理" : "查看";
          return <Space orientation="vertical" size={0}>
            <Button type="link" id={`candidate-action-${row.id}`} aria-label={`${label} ${row.name || "姓名待核对"}`}
              style={{ padding: 0, height: "auto", cursor: "pointer" }}
              onClick={() => { setDetailId(row.id); setDetailOpen(true); }}>{label}</Button>
            {pending.length > 0 && <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {pending[0].shortLabel}
            </Typography.Text>}
          </Space>;
        } },
      ]}
    />
      </>
    )}
    </>}
    {(tab === "arrivals" || tab === "unsigned") && (
      <CandidateArrivals
        key={tab}
        unsigned={tab === "unsigned"}
        day={tab === "unsigned" ? unsignedDay : arrivalsDay}
        onDayChange={nextDay => setPageState(prev => (tab === "unsigned" ? { ...prev, unsignedDay: nextDay } : { ...prev, arrivalsDay: nextDay }))}
        navigate={navigate}
      />
    )}
    {tab === "checkouts" && (
      <CandidateCheckouts
        page={checkoutsPage}
        onPageChange={nextPage => setPageState(prev => ({ ...prev, checkoutsPage: nextPage }))}
        onResolved={refreshPendingCheckouts}
        navigate={navigate}
      />
    )}
    {detailId !== undefined && <CandidateDialog key={detailId} id={detailId} open={detailOpen}
      onClose={() => setDetailOpen(false)} afterClose={returnToRow} refresh={records.reload}
      onOpenCheckouts={openCheckoutsFromDialog} navigate={navigate} />}
    {syncOpen && canUseSync && <CandidateSyncDialog permissions={syncPermissions} close={() => setSyncOpen(false)} refreshCandidates={records.reload} />}
  </EntityListPage>;
}

function CandidateDialog({ id, open, onClose, afterClose, refresh, onOpenCheckouts, navigate }: {
  id: number;
  open: boolean;
  onClose: () => void;
  afterClose: () => void;
  refresh: () => void;
  onOpenCheckouts?: () => void;
  navigate?: (path: string) => void;
}) {
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [assignScope, setAssignScope] = useState(false);
  const [material, setMaterial] = useState(false);
  const [link, setLink] = useState<{ url: string; expiresAt: string | null }>();
  const [linkCopied, setLinkCopied] = useState(false);
  const copyLink = async () => {
    if (!link) return;
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(link.url);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (!copied && typeof document !== "undefined") {
      try {
        const textarea = document.createElement("textarea");
        textarea.value = link.url;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        copied = document.execCommand("copy");
        document.body.removeChild(textarea);
      } catch {
        copied = false;
      }
    }
    if (copied) {
      setLinkCopied(true);
      window.setTimeout(() => setLinkCopied(false), 1800);
    } else {
      setLinkCopied(false);
      message.warning("复制失败，请手动选中上方链接复制");
    }
  };
  const load = useCallback((signal: AbortSignal) => hrApi.candidateDetail(id, signal), [id]);
  const record = useResource(load, { refreshOnPermissionsChanged: true });
  const mutation = useMutation(record.deny);
  const candidate = record.data;
  const saved = () => { refresh(); onClose(); };
  const busy = trainingBusy || mutation.pending;
  const pending = candidate ? candidatePendingActions(candidate) : [];
  const hasQuickActions = Boolean(
    candidate && (candidate.can_assign_scope || candidate.material_intake_id || (candidate.can_issue_material_link && !candidate.material_intake_id)),
  );
  const title = candidate ? <Space wrap><span>{candidate.name || "姓名待核对"}</span>
    <Typography.Text type="secondary">招聘编号 {textOrDash(candidate.recruitment_number)}</Typography.Text>
  </Space> : "候选人详情";

  return <Modal open={open} centered width={700} title={title} afterClose={afterClose} loading={record.loading}
    onCancel={() => { if (!busy) onClose(); }} footer={null}
    styles={{ body: { maxHeight: "65vh", overflowY: "auto", paddingRight: 8 } }}>
    {record.error && <Alert type="error" title={record.error.message} />}
    {candidate && <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      {pending.length > 0 && <Alert type="info" showIcon
        title={`待办理事项：${pending.map(item => item.shortLabel).join("、")}`}
        description={pending.map(item => item.hint).join("；")} />}
      {(hasQuickActions || link) && <Space wrap>
        {candidate.can_assign_scope && (
          <Button disabled={busy} onClick={() => setAssignScope(true)}>
            {needsTrainingScopeVerification(candidate) ? "核对培训归属" : "修改培训归属"}
          </Button>
        )}
        {candidate.can_issue_material_link && !candidate.material_intake_id && <Button type="primary" disabled={trainingBusy} loading={mutation.pending}
          onClick={() => void mutation.run(() => hrApi.issueOnboardingMaterialsLink(id),
            receipt => { setLink({ url: new URL(receipt.path, window.location.origin).href, expiresAt: receipt.expires_at ?? null }); setLinkCopied(false); refresh(); })}>生成入职资料链接</Button>}
        {candidate.material_intake_id && <Button disabled={busy} onClick={() => setMaterial(true)}>查看入职资料</Button>}
      </Space>}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {link && candidate.can_issue_material_link && (
        <Alert
          type="success"
          showIcon
          title="入职资料填写链接已生成"
          description={
            <Space orientation="vertical" size={4} style={{ width: "100%", minWidth: 0 }}>
              <Space align="center" wrap style={{ width: "100%", minWidth: 0 }}>
                <Typography.Text code style={{ maxWidth: "100%", wordBreak: "break-all", whiteSpace: "normal" }}>
                  {link.url}
                </Typography.Text>
                <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => void copyLink()}>
                  {linkCopied ? "已复制链接" : "一键复制链接"}
                </Button>
              </Space>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {link.expiresAt ? `有效至 ${formatDateTime(link.expiresAt)}，请发给候选人本人填写。` : "请发给候选人本人填写。"}
              </Typography.Text>
            </Space>
          }
        />
      )}
      <CandidateTrainingPanel row={candidate} busy={trainingBusy} setBusy={setTrainingBusy}
        loading={mutation.pending} saved={saved} onOpenCheckouts={onOpenCheckouts} navigate={navigate} />
      <Descriptions size="small" column={2} items={[
        { key: "employee", label: "当前员工编号", children: candidate.employee_no ?? "待核验或发号" },
        { key: "effective", label: "当前第一天状态", children: candidate.first_day_status || "待确定" },
        { key: "result", label: "当前培训结果", children: candidateTrainingResult(candidate) },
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
      <Collapse size="small" items={[{ key: "source", label: "最近一次成功读取的来源资料", children:
        <Descriptions column={2} size="small" items={[
        { key: "read", label: "读取时间", children: formatSourceTime(candidate.last_source_read_at) },
        { key: "sourceType", label: "来源", children: candidate.formal ? "飞书候选人库" : "历史副本" },
        { key: "sourceId", label: "来源记录", children: candidate.source_record_id ? "已关联飞书记录" : "—" },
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
