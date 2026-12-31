import { useCallback, useEffect, useRef, useState } from "react";
import { CopyOutlined } from "@ant-design/icons";
import { Alert, App, Button, Input, Modal, Pagination, Popover, Select, Space, Table, Tabs, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { ApiError, type Schema } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi } from "./api";
import { materialCheckLabels, materialMatchIssues } from "./materialMatchIssues";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { useMaterialRematch } from "./useMaterialRematch";

const statuses = { REVIEW: "关联异常", PENDING: "待关联", MATCHED: "已关联" } as const;
const pageSize = 25;
type ReviewStatus = keyof typeof statuses | "all";
type MaterialSubmissions = Awaited<ReturnType<typeof hrApi.materialSubmissions>>;
type OfferMaterialsViewState = {
  activeTab: "review" | "direct-entry";
  status: ReviewStatus;
  search: string;
  page: number;
};

const VALID_REVIEW_STATUSES = new Set<ReviewStatus>(["REVIEW", "PENDING", "MATCHED", "all"]);

function normalizeOfferMaterialsState(raw: unknown, fallback: OfferMaterialsViewState): OfferMaterialsViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<OfferMaterialsViewState>;
  return {
    activeTab: candidate.activeTab === "direct-entry" ? "direct-entry" : "review",
    status: typeof candidate.status === "string" && VALID_REVIEW_STATUSES.has(candidate.status as ReviewStatus)
      ? (candidate.status as ReviewStatus)
      : fallback.status,
    search: typeof candidate.search === "string" ? candidate.search : "",
    page: typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
  };
}

export function OfferMaterialsPage({ canIssue, canReview }: { canIssue: boolean; canReview: boolean }) {
  const [viewState, setViewState] = usePersistedState<OfferMaterialsViewState>(
    "hr.onboardingMaterials",
    () => ({ activeTab: canReview ? "review" : "direct-entry", status: "all", search: "", page: 1 }),
    { normalize: normalizeOfferMaterialsState },
  );
  const activeTab =
    viewState.activeTab === "direct-entry" && canIssue
      ? "direct-entry"
      : canReview
        ? "review"
        : "direct-entry";
  const [manualLink, setManualLink] = useState<{ url: string; expires: string | null }>();
  const [manualPending, setManualPending] = useState(false);
  const [manualError, setManualError] = useState<Error>();
  // 自动生成只尝试一次：失败后不再自动重试，避免接口持续报错时反复请求。
  const attempted = useRef(false);
  const generateManualLink = useCallback(async () => {
    attempted.current = true;
    setManualPending(true);
    setManualError(undefined);
    try {
      const result = await hrApi.issueManualOnboardingMaterialLink();
      const url = new URL(result.path, window.location.origin);
      url.searchParams.set("return_to", "/hr/onboarding-materials");
      setManualLink({
        url: url.href,
        expires: result.expires_at,
      });
    } catch (cause) {
      setManualError(cause instanceof Error ? cause : new Error("填写链接生成失败，请重试。"));
    } finally {
      setManualPending(false);
    }
  }, []);
  useEffect(() => {
    if (!canIssue || activeTab !== "direct-entry" || manualLink || manualPending || attempted.current) return;
    const timer = window.setTimeout(() => { void generateManualLink(); }, 0);
    return () => window.clearTimeout(timer);
  }, [activeTab, canIssue, generateManualLink, manualLink, manualPending]);
  const updateReviewFilters = useCallback(
    (patch: Partial<Pick<OfferMaterialsViewState, "status" | "search" | "page">>) => {
      setViewState(prev => ({ ...prev, ...patch }));
    },
    [setViewState],
  );
  const clearReviewFilters = useCallback(() => {
    setViewState(prev => ({ ...prev, status: "all", search: "", page: 1 }));
  }, [setViewState]);
  const directEntry = canIssue ? {
    key: "direct-entry",
    label: <span className="hr-material-direct-tab">打开入职资料填写页</span>,
    children: <ManualIntakePanel link={manualLink} pending={manualPending} error={manualError} generate={generateManualLink} />,
  } : null;
  return <EntityListPage title="入职资料表" showHeader={false}
    >
    <Tabs activeKey={activeTab} onChange={key => {
      const nextTab = key === "direct-entry" ? "direct-entry" : "review";
      setViewState(prev => ({ ...prev, activeTab: nextTab }));
      if (nextTab === "direct-entry" && !manualLink && !manualPending) void generateManualLink();
    }} items={[
      ...(canReview ? [{
        key: "review",
        label: "已提交资料",
        children: (
          <MaterialReview
            status={viewState.status}
            search={viewState.search}
            page={viewState.page}
            onChange={updateReviewFilters}
            onClear={clearReviewFilters}
          />
        ),
      }] : []),
      ...(directEntry ? [directEntry] : []),
    ]} destroyOnHidden />
  </EntityListPage>;
}

function ManualIntakePanel({ link, pending, error, generate }: {
  link?: { url: string; expires: string | null };
  pending: boolean;
  error?: Error;
  generate: () => Promise<void>;
}) {
  const [copied, setCopied] = useState(false);
  async function copyLink() {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link.url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }
  return <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
    {error && <Alert type="error" showIcon title={error.message} />}
    {link && <Alert type="success" showIcon title="填写链接已生成"
      description={<Space orientation="vertical" size="small" style={{ width: "100%", minWidth: 0 }}>
        <Space align="center" wrap style={{ width: "100%", minWidth: 0 }}>
          <Typography.Text
            code
            style={{ maxWidth: "100%", wordBreak: "break-all", overflowWrap: "anywhere", whiteSpace: "normal" }}
          >
            {link.url}
          </Typography.Text>
          <Button type="link" icon={<CopyOutlined />} onClick={() => void copyLink()}>
            {copied ? "已复制填写链接" : "复制填写链接"}
          </Button>
        </Space>
        <Space wrap>
          <Button type="primary" href={link.url} target="_blank" rel="noopener noreferrer">打开资料填写页</Button>
          <Button loading={pending} onClick={() => void generate()}>生成填写链接</Button>
        </Space>
        <Typography.Text type="secondary">
          {link.expires ? `有效至 ${formatDateTime(link.expires)}。` : "长期有效。"}每次生成独立链接，不会使已发放的未提交链接失效。
        </Typography.Text>
      </Space>} />}
    {!link && <Button loading={pending} onClick={() => void generate()}>生成填写链接</Button>}
  </Space>;
}

function MaterialReview({
  status,
  search,
  page,
  onChange,
  onClear,
}: {
  status: ReviewStatus;
  search: string;
  page: number;
  onChange: (patch: Partial<Pick<OfferMaterialsViewState, "status" | "search" | "page">>) => void;
  onClear: () => void;
}) {
  const load = useCallback((signal: AbortSignal) =>
    hrApi.materialSubmissions(status, search, (page - 1) * pageSize, signal), [status, search, page]);
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const handleClampPage = useCallback((nextPage: number) => {
    onChange({ page: nextPage });
  }, [onChange]);
  useClampPage(state.data?.count, page, pageSize, handleClampPage);
  const { message } = App.useApp();
  const offerSync = useMutation(state.deny);
  const reloadRef = useRef(state.reload);
  useEffect(() => {
    reloadRef.current = state.reload;
  }, [state.reload]);
  const [offerSyncResult, setOfferSyncResult] = useState<Schema["OnboardingOfferSourceSyncOut"]>();
  const [offerSyncJobId, setOfferSyncJobId] = useState<number | null>(null);
  const [offerSyncPollError, setOfferSyncPollError] = useState<string>();
  useEffect(() => {
    if (offerSyncJobId === null) return;
    let cancelled = false;
    let attempts = 0;
    const maxAttempts = 200;
    const controller = new AbortController();
    const poll = async () => {
      attempts += 1;
      if (attempts > maxAttempts) {
        setOfferSyncJobId(null);
        setOfferSyncPollError("飞书 Offer 同步等待超时，请稍后手动刷新列表确认结果");
        return;
      }
      try {
        const next = await hrApi.onboardingOfferSourceSyncStatus(offerSyncJobId, controller.signal);
        if (cancelled) return;
        setOfferSyncResult(next);
        if (next.state === "completed") {
          setOfferSyncJobId(null);
          void message.success?.(`已同步 ${next.synced} 条飞书 Offer 源表记录`);
          reloadRef.current();
        } else if (next.state === "failed") {
          setOfferSyncJobId(null);
          setOfferSyncPollError(next.error_message || "飞书 Offer 源表同步失败，请稍后重试");
        }
      } catch (err) {
        if (!cancelled && !(err instanceof DOMException && err.name === "AbortError")) {
          setOfferSyncJobId(null);
          setOfferSyncPollError(err instanceof Error ? err.message : "同步状态查询失败");
        }
      }
    };
    const timer = window.setInterval(() => { void poll(); }, 3000);
    return () => {
      cancelled = true;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [offerSyncJobId, message]);
  const offerSyncAvailable = state.data?.offer_sync_available ?? true;
  const accessDenied = state.error instanceof ApiError && [401, 403, 404].includes(state.error.status);
  const hasFilters = Boolean(search || status !== "all");
  return <>
    <FilterPanel onClear={hasFilters ? onClear : undefined}>
      <ControlledSearchInput
        aria-label="搜索姓名、招聘编号、员工编号或 Offer 来源"
        placeholder="姓名、招聘编号、员工编号或 Offer 来源"
        style={{ width: 340, maxWidth: "100%" }}
        value={search}
        onSearch={value => onChange({ page: 1, search: value })}
      />
      <Select aria-label="关联状态" placeholder="关联状态" style={{ minWidth: 148 }} value={status} onChange={value => onChange({ page: 1, status: value })}
        options={[{ value: "all", label: "关联状态：全部" }, ...Object.entries(statuses).map(([value, label]) => ({ value, label }))]} />
      <Button
        loading={offerSync.pending || offerSyncJobId !== null}
        disabled={!offerSyncAvailable}
        title={!offerSyncAvailable ? "当前环境未配置飞书 Offer 源表" : undefined}
        onClick={() => {
          setOfferSyncPollError(undefined);
          void offerSync.run(
            () => hrApi.syncOnboardingOfferSources(),
            summary => {
              setOfferSyncResult(summary);
              if ((summary.state === "queued" || summary.state === "running") && summary.job_id) {
                setOfferSyncJobId(summary.job_id);
                void message.success?.("已提交飞书 Offer 源表同步任务，后台正在异步拉取…");
              } else {
                void message.success?.(`已同步 ${summary.synced} 条飞书 Offer 源表记录`);
                state.reload();
              }
            },
          );
        }}
      >同步飞书 Offer</Button>
      <Button loading={state.loading} onClick={state.reload}>刷新</Button>
      {state.data && !offerSyncAvailable && (
        <Typography.Text type="secondary">当前环境未配置飞书 Offer 源表</Typography.Text>
      )}
    </FilterPanel>
    {(offerSync.error || offerSyncPollError) && <Alert type="error" showIcon title={offerSync.error?.message || offerSyncPollError} style={{ marginBottom: 12 }} />}
    {offerSyncResult && (offerSyncResult.state === "queued" || offerSyncResult.state === "running") && (
      <Alert type="info" showIcon style={{ marginBottom: 12 }} title="正在后台同步飞书 Offer 源表，完成后将自动刷新列表…" />
    )}
    {offerSyncResult && offerSyncResult.state === "completed" && <Alert type="success" showIcon closable onClose={() => setOfferSyncResult(undefined)}
      style={{ marginBottom: 12 }}
      title={`飞书 Offer 源表同步完成：已同步 ${offerSyncResult.synced} 条，待人工核对 ${offerSyncResult.needs_review} 条，停用 ${offerSyncResult.deactivated} 条`} />}
    {accessDenied ? <ResourceState error={state.error} reload={state.reload} /> :
      <MaterialReviewRows state={state} status={status} page={page} onPageChange={nextPage => onChange({ page: nextPage })} />}
  </>;
}

function MissingFieldsCell({ fields, complete }: { fields?: string[] | null; complete: boolean }) {
  if (!fields?.length) return <>{complete ? "—" : "待核对"}</>;
  if (fields.length <= 2) {
    const joined = fields.join("、");
    return (
      <Typography.Text ellipsis={{ tooltip: joined }} style={{ display: "block", maxWidth: "100%" }}>
        {joined}
      </Typography.Text>
    );
  }
  return (
    <Popover
      title={`共缺 ${fields.length} 项资料`}
      content={
        <div style={{ maxWidth: 340, display: "flex", flexWrap: "wrap", gap: 6 }}>
          {fields.map(item => (
            <Tag key={item} color="orange" style={{ marginInlineEnd: 0 }}>{item}</Tag>
          ))}
        </div>
      }
    >
      <div style={{ display: "flex", alignItems: "center", gap: 6, width: "100%", maxWidth: "100%", minWidth: 0, overflow: "hidden", cursor: "pointer" }}>
        <Tag color="orange" style={{ marginInlineEnd: 0, flexShrink: 0 }}>缺 {fields.length} 项</Tag>
        <Typography.Text ellipsis style={{ flex: 1, minWidth: 0 }}>{fields.slice(0, 2).join("、")} 等</Typography.Text>
      </div>
    </Popover>
  );
}

function formatOfferSource(value: string | null | undefined): string {
  if (!value) return "—";
  if (value === "manual") return "手动登记";
  if (value.startsWith("manual:")) return `手动登记 #${value.slice(7)}`;
  return value;
}

function MaterialReviewRows({ state, status, page, onPageChange }: {
  state: ReturnType<typeof useResource<MaterialSubmissions>>;
  status: ReviewStatus;
  page: number;
  onPageChange: (nextPage: number) => void;
}) {
  const { message } = App.useApp();
  const [selected, setSelected] = useState<number>();
  const [deleteTarget, setDeleteTarget] = useState<Schema["MaterialReviewRow"] | null>(null);
  const [deleteReason, setDeleteReason] = useState("");
  const deleteMut = useMutation();
  const retry = useMaterialRematch(state.reload, state.deny);
  const items = state.data?.items ?? [];
  const feedback = retry.feedback;
  const notice = feedback && <Alert type={feedback.type} showIcon role="status"
    title={`资料 #${feedback.id} · ${feedback.text}`} />;

  function openDeleteModal(row: Schema["MaterialReviewRow"]) {
    deleteMut.reset();
    setDeleteReason("");
    setDeleteTarget(row);
  }

  function closeDeleteModal() {
    if (deleteMut.pending) return;
    deleteMut.reset();
    setDeleteReason("");
    setDeleteTarget(null);
  }

  async function handleConfirmDelete() {
    if (!deleteTarget || !deleteReason.trim()) return;
    await deleteMut.run(
      () => hrApi.deleteOnboardingMaterial(deleteTarget.id, deleteReason.trim()),
      () => {
        message.success("已删除该条未关联入职资料");
        setDeleteReason("");
        setDeleteTarget(null);
        state.reload();
      },
    );
  }

  if (state.error) return <>
    {notice}
    <ResourceState error={state.error} reload={state.reload} />
  </>;
  return <>
    {feedback && !items.some(row => row.id === feedback.id) && notice}
    <Table rowKey="id" size="small" tableLayout="fixed" loading={state.loading} dataSource={items} pagination={false} scroll={{ x: 1700 }}
      expandable={{ showExpandColumn: false, expandedRowKeys: feedback ? [feedback.id] : [],
        expandedRowRender: row => row.id === feedback?.id ? notice : null }}
      locale={{ emptyText: status === "all" ? "暂无已提交资料" : "暂无此状态的已提交资料" }} columns={[
        { title: "姓名", dataIndex: "name", width: 96, ellipsis: true, render: value => value || "待核对" },
        { title: "联系方式", dataIndex: "phone", width: 112, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: value => value || "待核对" },
        { title: "Offer 来源", dataIndex: "source_key", width: 104, ellipsis: true, render: formatOfferSource },
        { title: "招聘编号", dataIndex: "recruitment_number", width: 116, ellipsis: true, render: value => value || "待核对" },
        { title: "员工编号", dataIndex: "employee_no", width: 118, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: value => value || "待关联" },
        { title: "企业账号关联", dataIndex: "enterprise_account_linked", width: 106, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), render: value => value === true ? "已关联" : "待核验" },
        { title: "提交时间", dataIndex: "submitted_at", width: 132, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: formatDateTime },
        {
          title: "本人资料",
          width: 92,
          onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }),
          render: (_, row) => row.material_check ? (
            <Tag color={row.material_check.state === "COMPLETE" ? "green" : "orange"} style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }}>
              {materialCheckLabels[row.material_check.state]}
            </Tag>
          ) : "—",
        },
        {
          title: "具体缺项",
          width: 204,
          onCell: () => ({ style: { overflow: "hidden" } }),
          render: (_, row) => (
            <MissingFieldsCell
              fields={row.material_check?.missing_fields}
              complete={row.material_check?.state === "COMPLETE"}
            />
          ),
        },
        { title: "关联状态", width: 88, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (_, row) => statuses[row.match_status] },
        {
          title: "关联异常",
          width: 204,
          onCell: () => ({ style: { overflow: "hidden" } }),
          render: (_, row) => {
            const issueText = materialMatchIssues[row.match_issue] ?? "—";
            return (
              <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0, maxWidth: "100%" }}>
                <Typography.Text ellipsis={{ tooltip: true }} style={{ maxWidth: "100%" }}>
                  {issueText}
                </Typography.Text>
                {row.has_registered_binding && row.match_issue && (
                  <Typography.Text type="secondary" ellipsis={{ tooltip: true }} style={{ maxWidth: "100%" }}>
                    原建档关联已保留
                  </Typography.Text>
                )}
              </div>
            );
          },
        },
        {
          title: "操作",
          width: 224,
          fixed: "right",
          onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }),
          render: (_, row) => (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 4, whiteSpace: "nowrap" }}>
              <Button type="link" style={{ paddingInline: 4 }} onClick={() => setSelected(row.id)}>查看资料</Button>
              {row.match_status !== "MATCHED" && (
                <Button
                  type="link"
                  style={{ paddingInline: 4 }}
                  loading={retry.pending.has(row.id)}
                  onClick={() => { void retry.run(row); }}
                >
                  {retry.pending.has(row.id) ? "核对中" : "重新核对关联"}
                </Button>
              )}
              {row.can_delete && (
                <Button type="link" danger style={{ paddingInline: 4 }} onClick={() => openDeleteModal(row)}>删除</Button>
              )}
            </div>
          ),
        },
      ]} />
    <Pagination current={page} pageSize={pageSize} showSizeChanger={false} showTotal={total => `共 ${total} 条`} total={state.data?.count ?? 0} onChange={onPageChange} />
    {selected !== undefined && <SubmittedMaterialDialog intakeId={selected} onSaved={state.reload} close={() => setSelected(undefined)} />}
    <Modal
      open={Boolean(deleteTarget)}
      destroyOnHidden
      title="删除未关联入职资料"
      okText="确认删除"
      cancelText="取消"
      okButtonProps={{ danger: true, disabled: !deleteReason.trim() }}
      confirmLoading={deleteMut.pending}
      onCancel={closeDeleteModal}
      onOk={() => void handleConfirmDelete()}
    >
      <Space orientation="vertical" style={{ width: "100%" }}>
        <Alert
          type="warning"
          showIcon
          title="仅可删除未关联入职清单且未绑定人员档案的孤立提交记录，删除后不可恢复"
          description={deleteTarget ? `记录 #${deleteTarget.id}（${deleteTarget.name || "待核对"}）` : undefined}
        />
        {deleteMut.error && <Alert type="error" showIcon title={deleteMut.error.message} />}
        <label htmlFor="delete-material-reason">删除原因（必填）</label>
        <Input.TextArea
          id="delete-material-reason"
          rows={3}
          maxLength={500}
          placeholder="请填写删除原因（如测试误提交、重复孤立记录等）"
          value={deleteReason}
          onChange={event => setDeleteReason(event.target.value)}
        />
      </Space>
    </Modal>
  </>;
}
