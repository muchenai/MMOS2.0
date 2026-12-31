import { useCallback, useRef, useState } from "react";
import { QrcodeOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  DatePicker,
  Form,
  Input,
  Modal,
  QRCode,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import dayjs, { type Dayjs } from "dayjs";
import type { components } from "@mmos/api-client";
import {
  projectTrainingApi,
  type ArrivalQuery,
  type TrainingCheckoutQuery,
} from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";
import { formatSourceTime } from "./candidateSourceLabels";
import { hrApi } from "./api";
import { ClampedCellText, copyNameText, DateRangePicker } from "@mmos/ui";
import { CandidateProfileValue } from "./CandidateProfileGroups";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import "./formal-candidates.css";

function trimText(value?: string) {
  const text = value?.trim();
  return text ? text : undefined;
}

function buildStringOptions(values?: readonly string[]) {
  return (values ?? []).map((value) => ({ label: value, value }));
}

function mergeOptions(prev: readonly string[], next?: readonly string[]) {
  if (!next?.length) return [...prev];
  return Array.from(new Set([...prev, ...next]));
}

function isIsoDate(raw: unknown): raw is string {
  return typeof raw === "string" && /^\d{4}-\d{2}-\d{2}$/.test(raw) && dayjs(raw).isValid();
}

type ArrivalFilters = Omit<ArrivalQuery, "unsigned">;

function normalizeArrivalFilters(raw: unknown, fallback: ArrivalFilters): ArrivalFilters {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<ArrivalFilters>;
  return {
    day: isIsoDate(candidate.day) ? candidate.day : fallback.day,
    q: trimText(typeof candidate.q === "string" ? candidate.q : undefined),
    project: trimText(typeof candidate.project === "string" ? candidate.project : undefined),
    recruiter: trimText(typeof candidate.recruiter === "string" ? candidate.recruiter : undefined),
    first_day_status: typeof candidate.first_day_status === "string" && candidate.first_day_status ? candidate.first_day_status : undefined,
  };
}

export function TrainingCheckoutCode() {
  const code = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState("");
  const link = new URL("/training-checkout", window.location.origin).href;
  return (
    <>
      <Button
        icon={<QrcodeOutlined />}
        onClick={() => {
          setStatus("");
          setOpen(true);
        }}
      >
        培训签退二维码
      </Button>
      {open && (
        <Modal
          open
          centered
          width={440}
          title="新人培训签退二维码"
          footer={null}
          onCancel={() => setOpen(false)}
        >
          <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              新人首日基础培训结束后，扫码或打开链接填写姓名和手机号提交签退。
            </Typography.Text>
            <Space wrap align="center" size="large">
              <div ref={code}>
                <QRCode value={link} size={172} />
              </div>
              <Space orientation="vertical">
                <Button
                  type="primary"
                  onClick={() => {
                    const canvas = code.current?.querySelector("canvas");
                    if (!canvas) return;
                    const anchor = document.createElement("a");
                    anchor.download = "新人培训签退二维码.png";
                    anchor.href = canvas.toDataURL("image/png");
                    anchor.click();
                  }}
                >
                  下载二维码
                </Button>
                <Button
                  onClick={() => {
                    void copyNameText(link).then((copied) =>
                      setStatus(copied ? "签退链接已复制" : "复制失败，请使用下方链接"),
                    );
                  }}
                >
                  复制签退链接
                </Button>
                <Typography.Link href={link} target="_blank" rel="noreferrer">
                  打开签退表单
                </Typography.Link>
                {status && <Typography.Text role="status">{status}</Typography.Text>}
              </Space>
            </Space>
          </Space>
        </Modal>
      )}
    </>
  );
}

type ArrivalFilterValues = {
  day?: Dayjs;
  q?: string;
  project?: string;
  recruiter?: string;
  first_day_status?: string;
};

export function CandidateArrivals({
  unsigned,
  day: controlledDay,
  onDayChange,
  navigate,
}: {
  unsigned: boolean;
  day?: string;
  onDayChange?: (day: string) => void;
  navigate?: (path: string) => void;
}) {
  const [form] = Form.useForm<ArrivalFilterValues>();
  const [defaultDay] = useState(() => dayjs().format("YYYY-MM-DD"));
  const [filters, setFilters, resetPersistedFilters] = usePersistedState<ArrivalFilters>(
    unsigned ? "hr.candidates.unsigned" : "hr.candidates.arrivals",
    { day: defaultDay },
    { normalize: normalizeArrivalFilters },
  );
  const activeDay = controlledDay ?? filters.day ?? defaultDay;
  const [cachedOptions, setCachedOptions] = useState<{
    key: string;
    projects: string[];
    recruiters: string[];
    first_day_statuses: string[];
  }>({ key: "", projects: [], recruiters: [], first_day_statuses: [] });

  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        projectTrainingApi.arrivals({ ...filters, day: activeDay, unsigned }, signal).then((data) => {
          const scopeKey = `${activeDay}:${unsigned}`;
          const opts = data.filter_options;
          setCachedOptions((prev) => {
            const sameScope = prev.key === scopeKey;
            return {
              key: scopeKey,
              projects: mergeOptions(sameScope ? prev.projects : [], opts?.projects),
              recruiters: mergeOptions(sameScope ? prev.recruiters : [], opts?.recruiters),
              first_day_statuses: mergeOptions(
                sameScope ? prev.first_day_statuses : [],
                opts?.first_day_statuses,
              ),
            };
          });
          return data;
        }),
      [filters, activeDay, unsigned],
    ),
    { refreshOnPermissionsChanged: true },
  );

  function applyFilters(values: ArrivalFilterValues) {
    const nextDay = (values.day ?? dayjs()).format("YYYY-MM-DD");
    onDayChange?.(nextDay);
    setFilters({
      day: nextDay,
      q: trimText(values.q),
      project: values.project,
      recruiter: values.recruiter,
      first_day_status: values.first_day_status,
    });
  }

  function resetFilters() {
    const today = dayjs();
    form.setFieldsValue({
      day: today,
      q: undefined,
      project: undefined,
      recruiter: undefined,
      first_day_status: undefined,
    });
    onDayChange?.(today.format("YYYY-MM-DD"));
    resetPersistedFilters();
  }

  const scopeKey = `${activeDay}:${unsigned}`;
  const liveOptions = state.data?.filter_options;
  const projectOptions = buildStringOptions(
    cachedOptions.key === scopeKey ? cachedOptions.projects : liveOptions?.projects,
  );
  const recruiterOptions = buildStringOptions(
    cachedOptions.key === scopeKey ? cachedOptions.recruiters : liveOptions?.recruiters,
  );
  const statusOptions = buildStringOptions(
    cachedOptions.key === scopeKey
      ? cachedOptions.first_day_statuses
      : liveOptions?.first_day_statuses,
  );

  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Form<ArrivalFilterValues>
        form={form}
        className="formal-candidates-filter-form"
        layout="vertical"
        initialValues={{
          day: activeDay ? dayjs(activeDay) : dayjs(),
          q: filters.q,
          project: filters.project,
          recruiter: filters.recruiter,
          first_day_status: filters.first_day_status,
        }}
        onFinish={applyFilters}
        onValuesChange={(changed, allValues) => {
          if (
            "day" in changed ||
            "project" in changed ||
            "recruiter" in changed ||
            "first_day_status" in changed ||
            ("q" in changed && !allValues.q)
          ) {
            applyFilters(allValues);
          }
        }}
      >
        <section
          className="formal-candidates-filter-card"
          aria-label={unsigned ? "未签退跟进筛选条件" : "应到名单筛选条件"}
        >
          <div className="formal-candidates-filter-grid">
            <Form.Item name="day" label="到岗日期">
              <DatePicker aria-label="人员到岗日期" allowClear={false} />
            </Form.Item>
            <Form.Item name="q" label="搜索">
              <Input placeholder="姓名、岗位或招聘编号" maxLength={128} allowClear />
            </Form.Item>
            <Form.Item name="project" label="需求项目">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部项目"
                options={projectOptions}
              />
            </Form.Item>
            <Form.Item name="recruiter" label="招聘联络人">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部联络人"
                options={recruiterOptions}
              />
            </Form.Item>
            <Form.Item name="first_day_status" label="第一天状态">
              <Select allowClear placeholder="全部状态" options={statusOptions} />
            </Form.Item>
            <div className="formal-candidates-filter-actions formal-candidates-filter-actions--span3">
              <Button type="primary" htmlType="submit" aria-label="查询应到名单">
                查询
              </Button>
              <Button onClick={resetFilters}>重置</Button>
              <Button onClick={state.reload}>刷新名单</Button>
              <Typography.Text type="secondary" style={{ whiteSpace: "nowrap", flexShrink: 0 }}>
                {state.data?.total ?? 0} 人
              </Typography.Text>
            </div>
          </div>
        </section>
      </Form>
      {state.error && <Alert type="error" title={state.error.message} />}
      <Table
        rowKey="id"
        sticky
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 1110 }}
        columns={[
          {
            title: "姓名",
            dataIndex: "name",
            width: 144,
            render: (value, row) =>
              navigate ? (
                <Button
                  type="link"
                  style={{
                    paddingInline: 0,
                    height: "auto",
                    maxWidth: "100%",
                    whiteSpace: "normal",
                    textAlign: "left",
                  }}
                  onClick={() => navigate(`/hr/candidates/${row.id}`)}
                >
                  {value || "姓名待核对"}
                </Button>
              ) : (
                value || "姓名待核对"
              ),
          },
          {
            title: "招聘编号",
            dataIndex: "recruitment_number",
            width: 150,
            render: (value) => value || "—",
          },
          { title: "需求项目", dataIndex: "project", width: 200 },
          {
            title: "项目负责人",
            dataIndex: "project_owner",
            width: 140,
            render: (value) => {
              if (Array.isArray(value)) {
                const names = value
                  .map((item) => (typeof item === "object" && item ? item.name : item))
                  .filter(Boolean);
                return names.length ? names.join("、") : "—";
              }
              if (value && typeof value === "object" && "name" in value) {
                return String((value as { name?: unknown }).name || "—");
              }
              return value ? String(value) : "—";
            },
          },
          { title: "招聘联络人", dataIndex: "recruiter", width: 120 },
          { title: "应聘岗位", dataIndex: "role", width: 180 },
          {
            title: "第一天状态",
            dataIndex: "first_day_status",
            width: 130,
            render: (value) => value || "待确定",
          },
        ]}
      />
    </Space>
  );
}

type Checkout = components["schemas"]["TrainingCheckoutRow"];
function CandidateChoice({
  name,
  value,
  onChange,
}: {
  name: string;
  value?: number;
  onChange?: (value: number) => void;
}) {
  const [search, setSearch] = useState(name);
  const options = useResource(
    useCallback(
      (signal: AbortSignal) => hrApi.candidatePage({ q: search, page: 1, page_size: 30 }, signal),
      [search],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <Select
      showSearch
      filterOption={false}
      value={value}
      onChange={onChange}
      onSearch={setSearch}
      loading={options.loading}
      options={options.data?.items.map((row) => ({
        value: row.id,
        label: [
          row.name || "姓名待核对",
          row.recruitment_number?.trim() || `候选人 #${row.id}`,
          row.training_project_name || row.training_department_name || row.project || "归属待核对",
          row.arrival_date || "日期待核对",
        ].join(" · "),
      }))}
    />
  );
}
type CheckoutFilterValues = {
  q?: string;
  submitted_range?: [Dayjs | null, Dayjs | null] | null;
  intention?: string;
  match_state?: string;
  project?: string;
  training_location?: string;
};

const checkoutIntentionOptions = [
  { label: "参与项目培训", value: "participate" },
  { label: "放弃培训", value: "decline" },
];

const checkoutMatchStateOptions = [
  { label: "已关联", value: "matched" },
  { label: "待核对", value: "pending" },
];

type CheckoutFilters = Omit<TrainingCheckoutQuery, "page" | "page_size">;
type CheckoutPersistedState = {
  page: number;
  filters: CheckoutFilters;
};

function normalizeCheckoutState(raw: unknown, fallback: CheckoutPersistedState): CheckoutPersistedState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<CheckoutPersistedState>;
  const rawFilters = candidate.filters && typeof candidate.filters === "object" ? candidate.filters : {};
  return {
    page: typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
    filters: {
      q: trimText(typeof rawFilters.q === "string" ? rawFilters.q : undefined),
      submitted_from: isIsoDate(rawFilters.submitted_from) ? rawFilters.submitted_from : undefined,
      submitted_to: isIsoDate(rawFilters.submitted_to) ? rawFilters.submitted_to : undefined,
      intention: typeof rawFilters.intention === "string" && rawFilters.intention ? rawFilters.intention : undefined,
      match_state: typeof rawFilters.match_state === "string" && rawFilters.match_state ? rawFilters.match_state : undefined,
      project: trimText(typeof rawFilters.project === "string" ? rawFilters.project : undefined),
      training_location: trimText(typeof rawFilters.training_location === "string" ? rawFilters.training_location : undefined),
    },
  };
}

export function CandidateCheckouts({
  page: controlledPage,
  onPageChange,
  onResolved,
  navigate,
}: {
  page?: number;
  onPageChange?: (page: number) => void;
  onResolved?: () => void;
  navigate?: (path: string) => void;
}) {
  const [form] = Form.useForm<CheckoutFilterValues>();
  const [persisted, setPersisted, resetPersisted] = usePersistedState<CheckoutPersistedState>(
    "hr.candidates.checkouts",
    { page: 1, filters: {} },
    { normalize: normalizeCheckoutState },
  );
  const { filters } = persisted;
  const page = controlledPage ?? persisted.page;
  const setPage = useCallback((nextPage: number) => {
    setPersisted((prev) => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
    onPageChange?.(nextPage);
  }, [setPersisted, onPageChange]);
  const [resolving, setResolving] = useState<Checkout>();
  const [cachedOptions, setCachedOptions] = useState<{
    projects: string[];
    training_locations: string[];
  }>({ projects: [], training_locations: [] });

  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        projectTrainingApi.checkouts({ ...filters, page, page_size: 20 }, signal).then((data) => {
          const opts = data.filter_options;
          setCachedOptions((prev) => ({
            projects: mergeOptions(prev.projects, opts?.projects),
            training_locations: mergeOptions(prev.training_locations, opts?.training_locations),
          }));
          return data;
        }),
      [filters, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.total, page, 20, setPage);
  const mutation = useMutation(state.deny);

  function applyFilters(values: CheckoutFilterValues) {
    onPageChange?.(1);
    setPersisted({
      page: 1,
      filters: {
        q: trimText(values.q),
        submitted_from: values.submitted_range?.[0]?.format("YYYY-MM-DD"),
        submitted_to: values.submitted_range?.[1]?.format("YYYY-MM-DD"),
        intention: values.intention,
        match_state: values.match_state,
        project: values.project,
        training_location: values.training_location,
      },
    });
  }

  function resetFilters() {
    form.resetFields();
    form.setFieldsValue({
      q: undefined,
      submitted_range: undefined,
      intention: undefined,
      match_state: undefined,
      project: undefined,
      training_location: undefined,
    });
    onPageChange?.(1);
    resetPersisted();
  }

  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert
        type="info"
        showIcon
        title="新人到岗当天扫码且姓名、手机号与招聘登记一致会自动关联；非到岗当天补签退或信息有误的记录会留在「待核对」，请点击右侧「核对」手动关联到候选人后即可解锁培训评定。"
      />
      <Form<CheckoutFilterValues>
        form={form}
        className="formal-candidates-filter-form"
        layout="vertical"
        initialValues={{
          q: filters.q,
          submitted_range:
            filters.submitted_from || filters.submitted_to
              ? [
                  filters.submitted_from ? dayjs(filters.submitted_from) : null,
                  filters.submitted_to ? dayjs(filters.submitted_to) : null,
                ]
              : undefined,
          intention: filters.intention,
          match_state: filters.match_state,
          project: filters.project,
          training_location: filters.training_location,
        }}
        onFinish={applyFilters}
        onValuesChange={(changed, allValues) => {
          if (
            "submitted_range" in changed ||
            "intention" in changed ||
            "match_state" in changed ||
            "project" in changed ||
            "training_location" in changed ||
            ("q" in changed && !allValues.q)
          ) {
            applyFilters(allValues);
          }
        }}
      >
        <section className="formal-candidates-filter-card" aria-label="已签退筛选条件">
          <div className="formal-candidates-filter-grid">
            <Form.Item name="q" label="搜索">
              <Input placeholder="姓名或电话号码" maxLength={128} allowClear />
            </Form.Item>
            <Form.Item name="submitted_range" label="提交日期">
              <DateRangePicker allowEmpty={[true, true]} placeholder={["提交日期起", "提交日期止"]} />
            </Form.Item>
            <Form.Item name="intention" label="培训意向">
              <Select allowClear placeholder="全部意向" options={checkoutIntentionOptions} />
            </Form.Item>
            <Form.Item name="match_state" label="关联结果">
              <Select allowClear placeholder="全部结果" options={checkoutMatchStateOptions} />
            </Form.Item>
            <Form.Item name="project" label="需求项目">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部项目"
                options={buildStringOptions(
                  cachedOptions.projects.length
                    ? cachedOptions.projects
                    : state.data?.filter_options?.projects,
                )}
              />
            </Form.Item>
            <Form.Item name="training_location" label="实际培训地点">
              <Select
                allowClear
                showSearch
                optionFilterProp="label"
                placeholder="全部地点"
                options={buildStringOptions(
                  cachedOptions.training_locations.length
                    ? cachedOptions.training_locations
                    : state.data?.filter_options?.training_locations,
                )}
              />
            </Form.Item>
            <div className="formal-candidates-filter-actions formal-candidates-filter-actions--span2">
              <Button type="primary" htmlType="submit" aria-label="查询签退记录">
                查询
              </Button>
              <Button onClick={resetFilters}>重置</Button>
              <Button onClick={state.reload}>刷新签退记录</Button>
              <Typography.Text type="secondary" style={{ whiteSpace: "nowrap", flexShrink: 0 }}>
                共 {state.data?.total ?? 0} 条
              </Typography.Text>
            </div>
          </div>
        </section>
      </Form>
      {state.error && <Alert type="error" title={state.error.message} />}
      {mutation.error && !resolving && <Alert type="error" title={mutation.error.message} />}
      <Table
        rowKey="id"
        sticky
        tableLayout="fixed"
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 1540 }}
        pagination={{
          current: page,
          total: state.data?.total ?? 0,
          pageSize: 20,
          onChange: setPage,
        }}
        columns={[
          {
            title: "姓名",
            dataIndex: "name",
            width: 128,
            render: (value, row) =>
              row.candidate_id && navigate ? (
                <Button
                  type="link"
                  style={{
                    paddingInline: 0,
                    height: "auto",
                    maxWidth: "100%",
                    whiteSpace: "normal",
                    textAlign: "left",
                  }}
                  onClick={() => navigate(`/hr/candidates/${row.candidate_id}`)}
                >
                  {value}
                </Button>
              ) : (
                value
              ),
          },
          {
            title: "电话号码",
            dataIndex: "phone",
            width: 138,
            onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }),
            onCell: () => ({ style: { whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" } }),
          },
          { title: "提交时间", dataIndex: "submitted_at", width: 152, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: formatSourceTime },
          {
            title: "培训意向",
            dataIndex: "intention",
            width: 112,
            render: (value) => (value === "participate" ? "参与项目培训" : "放弃培训"),
          },
          { title: "实际培训地点", dataIndex: "training_location", width: 124 },
          { title: "工作地点", dataIndex: "work_location", width: 112 },
          { title: "需求项目", dataIndex: "project", width: 156 },
          {
            title: "培训群链接",
            dataIndex: "group_link",
            width: 156,
            render: (value) =>
              value ? (
                <ClampedCellText>
                  <CandidateProfileValue value={value} />
                </ClampedCellText>
              ) : (
                <CandidateProfileValue value={value} />
              ),
          },
          {
            title: "放弃原因",
            dataIndex: "decline_reason",
            width: 156,
            render: (value: string | null | undefined) => <ClampedCellText text={value} />,
          },
          {
            title: "关联结果",
            key: "match",
            width: 136,
            render: (_, row) =>
              row.match_state === "matched" ? (
                <Tag color="green">已关联</Tag>
              ) : (
                <Space size={4} wrap={false}>
                  <Tag color="orange">待核对</Tag>
                  {state.data?.can_resolve && (
                    <Button type="link" style={{ paddingInline: 4 }} onClick={() => setResolving(row)}>
                      核对
                    </Button>
                  )}
                </Space>
              ),
          },
          {
            title: "飞书同步状态",
            key: "writeback",
            width: 168,
            onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }),
            render: (_, row) => (
              <Space size={4}>
                {(
                  {
                    pending: "待同步",
                    running: "同步中",
                    blocked: "配置待核对",
                    failed: "同步失败",
                    succeeded: "已同步飞书",
                    superseded: "已由后续结论替代",
                  } as Record<string, string>
                )[row.writeback_state ?? ""] ?? "等待关联"}
                {row.can_retry_writeback && row.candidate_id && (
                  <Button
                    type="link"
                    style={{ paddingInline: 4 }}
                    loading={mutation.pending}
                    onClick={() =>
                      void mutation.run(
                        () => projectTrainingApi.retryWriteback(row.candidate_id!),
                        state.reload,
                      )
                    }
                  >
                    重新同步
                  </Button>
                )}
              </Space>
            ),
          },
        ]}
      />
      {resolving && (
        <Modal
          open
          title={`核对签退 · ${resolving.name}`}
          footer={null}
          onCancel={() => !mutation.pending && setResolving(undefined)}
        >
          <Typography.Paragraph>
            请核实本人、到岗日期与实际参训项目，选择正确的候选人记录。
          </Typography.Paragraph>
          <Form<{ candidate_id: number; reason: string }>
            layout="vertical"
            onFinish={(values) =>
              void mutation.run(
                () =>
                  projectTrainingApi.resolve(resolving.id, {
                    ...values,
                    expected_version: resolving.version,
                  }),
                () => {
                  setResolving(undefined);
                  state.reload();
                  onResolved?.();
                },
              )
            }
          >
            <Form.Item name="candidate_id" label="候选人" rules={[{ required: true }]}>
              <CandidateChoice name={resolving.name} />
            </Form.Item>
            <Form.Item
              name="reason"
              label="核对依据"
              rules={[{ required: true, whitespace: true }]}
            >
              <Input.TextArea maxLength={2000} />
            </Form.Item>
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Button type="primary" htmlType="submit" loading={mutation.pending}>
              确认关联
            </Button>
          </Form>
        </Modal>
      )}
    </Space>
  );
}
