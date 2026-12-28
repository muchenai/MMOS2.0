import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Checkbox, DatePicker, Drawer, Form, Input, Modal, Pagination, Select, Space, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { ClampedCellText } from "@mmos/ui";
import { createUuid } from "../../shared/api/idempotencyKey";
import { FileUploadButton } from "../../shared/components/FileUploadButton";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { hrApi, type HistoricalContractDraft, type HistoricalContractRow } from "../hr/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { executionLabels } from "./contractExecution";
import { contractScenariosApi, type PersonScenarioContractItem } from "./contractScenariosApi";

const pageSize = 25;

type HistoricalContractsFiltersState = {
  search: string;
  page: number;
  includeDeleted: boolean;
  contractType: string | undefined;
  signingStatus: "unknown" | "unsigned" | "signed" | undefined;
  executionState: string | undefined;
};

const initialHistoricalContractsState: HistoricalContractsFiltersState = {
  search: "",
  page: 1,
  includeDeleted: false,
  contractType: undefined,
  signingStatus: undefined,
  executionState: undefined,
};

function normalizeHistoricalContractsState(
  raw: unknown,
  fallback: HistoricalContractsFiltersState,
): HistoricalContractsFiltersState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
    includeDeleted: typeof obj.includeDeleted === "boolean" ? obj.includeDeleted : fallback.includeDeleted,
    contractType: typeof obj.contractType === "string" && obj.contractType ? obj.contractType : undefined,
    signingStatus:
      obj.signingStatus === "unknown" || obj.signingStatus === "unsigned" || obj.signingStatus === "signed"
        ? obj.signingStatus
        : undefined,
    executionState:
      typeof obj.executionState === "string" && Object.hasOwn(executionLabels, obj.executionState)
        ? obj.executionState
        : undefined,
  };
}

export function HistoricalContractsDrawer({ close }: { close: () => void }) {
  const [filters, setFilters, resetFilters] = usePersistedState<HistoricalContractsFiltersState>(
    "hr.contracts.history",
    initialHistoricalContractsState,
    { normalize: normalizeHistoricalContractsState },
  );
  const { search, page, includeDeleted, contractType, signingStatus, executionState } = filters;
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<number>();
  const [historyId, setHistoryId] = useState<number>();
  const [stateAction, setStateAction] = useState<{ id: number; deleted: boolean; revision: number }>();
  const [cachedTypes, setCachedTypes] = useState<string[]>(["劳动合同", "实习生协议", "兼职劳务合同"]);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const exporting = useMutation();
  const load = useCallback(
    (signal: AbortSignal) => hrApi.historicalContractsWithDeleted({
      search: search.trim(), offset: (page - 1) * pageSize, include_deleted: includeDeleted,
      contract_type: (contractType ?? "").trim(), signing_status: signingStatus, execution_state: executionState ?? "",
    }, signal).then(data => {
      const types = (data as { contract_types?: string[] }).contract_types;
      if (types?.length) {
        setCachedTypes(prev => Array.from(new Set([...prev, ...types])));
      }
      return data;
    }),
    [contractType, executionState, includeDeleted, page, search, signingStatus],
  );
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const clampPage = useCallback((nextPage: number) => setFilters(prev => ({ ...prev, page: nextPage })), [setFilters]);
  useClampPage(state.data?.count, page, pageSize, clampPage);
  const hasFilters = Boolean(search) || includeDeleted || Boolean(contractType) || Boolean(signingStatus) || Boolean(executionState);

  const editing = state.data?.items.find(row => row.id === editingId && row.can_edit);
  const history = state.data?.items.find(row => row.id === historyId && (row.can_edit || row.can_restore));

  function downloadExport(blob: Blob) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "historical-employment-contracts.zip";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const exportableIds = (state.data?.items ?? []).filter(row => row.can_download_original).map(row => row.id);
  const selectedForExport = selectedIds.filter(id => exportableIds.includes(id));
  return <Drawer open title="历史合同" size="min(1180px, 94vw)" onClose={close} destroyOnHidden
    extra={<Space>
      {selectedForExport.length > 0 && <Button loading={exporting.pending}
        disabled={selectedForExport.length > 30} onClick={() => void exporting.run(
          () => hrApi.exportHistoricalContracts(selectedForExport), downloadExport
        )}>导出所选原件</Button>}
      {state.data?.can_add && <Button type="primary" onClick={() => setAdding(true)}>补录合同</Button>}
    </Space>}>
    <Space wrap>
      <ControlledSearchInput aria-label="姓名或员工编号" placeholder="姓名或员工编号" value={search}
        onSearch={value => setFilters(prev => ({ ...prev, page: 1, search: value }))} />
      <Checkbox checked={includeDeleted} onChange={event => setFilters(prev => ({ ...prev, page: 1, includeDeleted: event.target.checked }))}>
        显示已删除
      </Checkbox>
      <Select aria-label="筛选合同类型" placeholder="合同类型" allowClear showSearch
        optionFilterProp="label" value={contractType} style={{ width: 150 }}
        onChange={value => setFilters(prev => ({ ...prev, page: 1, contractType: value }))}
        options={cachedTypes.map(value => ({ value, label: value }))} />
      <Select aria-label="签署状态" placeholder="签署状态" allowClear value={signingStatus}
        onChange={value => setFilters(prev => ({ ...prev, page: 1, signingStatus: value }))} style={{ width: 130 }}
        options={[{ value: "unknown", label: "待确认" }, { value: "unsigned", label: "未签署" }, { value: "signed", label: "已签署" }]} />
      <Select aria-label="执行状态" placeholder="执行状态" allowClear value={executionState}
        onChange={value => setFilters(prev => ({ ...prev, page: 1, executionState: value }))} style={{ width: 150 }}
        options={Object.entries(executionLabels).map(([value, label]) => ({ value, label }))} />
      {hasFilters && <Button onClick={resetFilters}>清除条件</Button>}
    </Space>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {exporting.error && <Alert type="error" title={exporting.error.message} />}
      <Table rowKey="id" size="small" pagination={false} loading={state.loading} scroll={{ x: 1120 }}
        rowSelection={exportableIds.length ? {
          selectedRowKeys: selectedForExport,
          onChange: keys => setSelectedIds(keys.map(Number)),
          getCheckboxProps: row => ({ disabled: !row.can_download_original }),
        } : undefined}
        dataSource={state.data?.items ?? []} columns={[
          { title: "姓名", dataIndex: "person_name", width: 100 },
          { title: "员工编号", dataIndex: "employee_no", width: 140, render: value => value || "—" },
          { title: "合同编号", dataIndex: "contract_number", width: 150, ellipsis: true, render: value => value || "—" },
          { title: "类型", dataIndex: "contract_type", width: 110, render: (value, row) => <Space size={4} wrap>
            <span>{value || "—"}</span>
            {row.contract_category && <Tag>{categoryLabels[row.contract_category] ?? row.contract_category}</Tag>}
          </Space> },
          { title: "签约主体", width: 160, ellipsis: true, render: (_, row) => row.company_name || row.affiliation || "—" },
          { title: "关联合同", width: 140, render: (_, row) => {
            const links: string[] = [];
            if (row.replaces_contract_id) links.push(`替换 #${row.replaces_contract_id}`);
            if (row.terminates_contract_id) links.push(`解除 #${row.terminates_contract_id}`);
            return links.length ? links.join(" / ") : "—";
          } },
          { title: "状态", width: 160, render: (_, row) => <Space orientation="vertical" size={2}>
            <Space size={4} wrap>
              {row.deleted ? <Tag>已删除</Tag> : <Tag color="green">正常</Tag>}
              {row.pending_review && <Tag color="warning">待核对</Tag>}
            </Space>
            {row.pending_review && row.pending_review_reason && (
              <Typography.Text type="warning" style={{ fontSize: 12 }}>
                {row.pending_review_reason}
              </Typography.Text>
            )}
          </Space> },
          { title: "执行状态", width: 150, render: (_, row) => <Space orientation="vertical" size={0}>
            <Tag color={row.execution.state === "in_effect" ? "green" : undefined}>{executionLabels[row.execution.state]}</Tag>
            {row.execution.termination_effective_on && <span>终止生效日 {row.execution.termination_effective_on}</span>}
          </Space> },
          { title: "原件", width: 170, render: (_, row) => row.can_view_original
            ? <Space size={4} wrap>
              <Button type="link" size="small" style={{ paddingInline: 4 }} target="_blank" rel="noopener noreferrer" href={"/api/v1/hr/historical-contracts/" + row.id + "/pdf?download=false"}>查看原件</Button>
              {row.can_download_original && <Button type="link" size="small" style={{ paddingInline: 4 }} href={"/api/v1/hr/historical-contracts/" + row.id + "/pdf"}>下载原件</Button>}
            </Space>
            : row.has_original ? "已归档" : "待补齐" },
          ...(state.data?.items.some(row => row.can_edit || row.can_restore) ? [{
            title: "操作", width: 220, fixed: "right" as const, render: (_: unknown, row: HistoricalContractRow) => (row.can_edit || row.can_restore) && <Space size={4} wrap>
                {row.can_edit && <Button type="link" size="small" style={{ paddingInline: 4 }} onClick={() => setEditingId(row.id)}>补齐或更正</Button>}
                {(row.revision ?? 0) > 0 && <Button type="link" size="small" style={{ paddingInline: 4 }} onClick={() => setHistoryId(row.id)}>更正记录</Button>}
                <Button type="link" size="small" style={{ paddingInline: 4 }} danger={!row.deleted} onClick={() => setStateAction({
                  id: row.id, deleted: !row.deleted, revision: row.revision ?? 0,
                })}>{row.deleted ? "恢复" : "删除"}</Button>
              </Space>,
          }] : []),
        ]} />
      <Pagination current={page} pageSize={pageSize} total={state.data?.count ?? 0}
        showSizeChanger={false} onChange={nextPage => setFilters(prev => ({ ...prev, page: nextPage }))} />
    </>}
    {adding && state.data?.can_add && <HistoricalContractForm close={() => setAdding(false)}
      saved={() => { setAdding(false); setFilters(prev => ({ ...prev, page: 1 })); state.reload(); }} />}
    {editing && <HistoricalContractForm key={editing.id} editing={editing} close={() => setEditingId(undefined)}
      saved={() => { setEditingId(undefined); state.reload(); }} />}
    {history && <HistoricalChangesDialog key={history.id} contractId={history.id} close={() => setHistoryId(undefined)} />}
    {stateAction && <HistoricalContractStateDialog action={stateAction} close={() => setStateAction(undefined)}
      saved={() => { setStateAction(undefined); state.reload(); }} />}
  </Drawer>;
}

const categoryLabels: Record<string, string> = {
  MAIN: "主合同",
  AUXILIARY: "附属协议",
  TERMINATION: "解除协议",
  SPECIAL_CONFIRMATION: "专项确认书",
};

const changeLabels: Record<string, string> = {
  contract_number: "合同编号", contract_type: "合同类型", contract_form: "合同形式",
  affiliation: "归属", company_id: "签约主体公司", contract_category: "合同分类",
  signed_at: "实际签署时间", term_type: "期限类型", starts_on: "开始日期",
  ends_on: "截止日期", termination_effective_on: "终止生效日", original_digest: "原件版本摘要",
  status: "台账状态",
};

function changeValue(field: string, value: string | null) {
  if (!value) return "未填写";
  if (field === "signed_at") return formatDateTime(value);
  if (field === "term_type") return value === "fixed" ? "固定期限" : "无固定期限";
  return value;
}

function originalVersionLink(contractId: number, version: string | null, label: string) {
  if (!version || !/^[0-9a-f]{64}$/.test(version)) return "未归档";
  return <a target="_blank" rel="noopener noreferrer"
    href={`/api/v1/hr/historical-contracts/${contractId}/pdf?download=false&version=${version}`}>{label}</a>;
}

function HistoricalChangesDialog({ contractId, close }: { contractId: number; close: () => void }) {
  const [page, setPage] = useState(1);
  const load = useCallback((signal: AbortSignal) =>
    hrApi.historicalContractChanges(contractId, (page - 1) * pageSize, signal), [contractId, page]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  return <Modal open title="历史合同更正记录" footer={null} width={920} onCancel={close}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Table rowKey="id" size="small" loading={state.loading} dataSource={state.data?.items ?? []} scroll={{ x: 820 }}
        pagination={false} columns={[
          { title: "更正时间", dataIndex: "created_at", width: 164, render: formatDateTime },
          { title: "操作人", width: 112, render: (_, row) => row.actor_name || (row.actor_id ? `#${row.actor_id}` : "—") },
          { title: "版本", dataIndex: "revision", width: 68 },
          { title: "更正依据", dataIndex: "reason", width: 180, render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
          { title: "更正内容", width: 296, render: (_, row) => row.changes.length
            ? <ClampedCellText>
                <ul>{row.changes.map(change => <li key={change.field} style={{ overflowWrap: "anywhere" }}>
                  {change.field === "original_digest"
                    ? <>{originalVersionLink(contractId, change.before, "查看更正前原件")} → {originalVersionLink(contractId, change.after, "查看更正后原件")}</>
                    : <>{changeLabels[change.field] ?? change.field}{" "}{changeValue(change.field, change.before)} → {changeValue(change.field, change.after)}</>}
                </li>)}</ul>
              </ClampedCellText>
            : "暂无可查看的字段前后值" },
        ]} />
      {(state.data?.count ?? 0) > pageSize && <Pagination current={page} pageSize={pageSize}
        total={state.data?.count ?? 0} showSizeChanger={false} onChange={setPage} />}
    </>}
  </Modal>;
}

function HistoricalContractStateDialog({ action, close, saved }: {
  action: { id: number; deleted: boolean; revision: number }; close: () => void; saved: () => void;
}) {
  const [reason, setReason] = useState("");
  const mutation = useMutation();
  return <Modal open title={action.deleted ? "删除历史合同" : "恢复历史合同"}
    okText={action.deleted ? "确认删除" : "确认恢复"} confirmLoading={mutation.pending}
    okButtonProps={{ danger: action.deleted, disabled: !reason.trim() }}
    onCancel={() => { if (!mutation.pending) close(); }}
    onOk={() => void mutation.run(
      () => action.deleted
        ? hrApi.deleteHistoricalContract(action.id, { reason: reason.trim(), expected_revision: action.revision })
        : hrApi.restoreHistoricalContract(action.id, { reason: reason.trim(), expected_revision: action.revision }),
      saved,
    )}>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Input.TextArea aria-label="处理依据" maxLength={200} value={reason}
      onChange={event => setReason(event.target.value)} placeholder="请填写处理依据" />
  </Modal>;
}

type DateInputValue = Dayjs | string | null | undefined;
type Values = Omit<HistoricalContractDraft, "request_key" | "starts_on" | "ends_on" | "signed_at"> & {
  starts_on?: DateInputValue;
  ends_on?: DateInputValue;
  signed_at?: DateInputValue;
  termination_effective_on?: DateInputValue;
};

function formatDateInput(value: DateInputValue): string | null {
  if (!value) return null;
  return dayjs.isDayjs(value) ? value.format("YYYY-MM-DD") : value;
}

function formatDateTimeMinutesInput(value: DateInputValue): string | null {
  if (!value) return null;
  if (dayjs.isDayjs(value)) {
    return value.isValid() ? value.format("YYYY-MM-DD HH:mm") : null;
  }
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = dayjs(trimmed.replace("T", " ").slice(0, 16));
  return parsed.isValid() ? parsed.format("YYYY-MM-DD HH:mm") : null;
}

function HistoricalContractForm({ close, saved, editing }: {
  close: () => void; saved: () => void; editing?: HistoricalContractRow;
}) {
  const [search, setSearch] = useState("");
  const [file, setFile] = useState<File>();
  const [requestKey] = useState(createUuid);
  const [companyOptions, setCompanyOptions] = useState<Array<{ id: number; name: string }>>([]);
  const [personContracts, setPersonContracts] = useState<PersonScenarioContractItem[]>([]);
  const [contractsLoading, setContractsLoading] = useState(false);
  const [form] = Form.useForm<Values>();
  const termType = Form.useWatch("term_type", form);
  const watchedPersonId = Form.useWatch("person_id", form);
  useEffect(() => {
    const controller = new AbortController();
    void contractScenariosApi
      .options(controller.signal)
      .then(res => {
        setCompanyOptions((res.companies ?? []) as Array<{ id: number; name: string }>);
      })
      .catch(() => {
        // 兼容无专项场景权限或旧测试 mock，静默降级为仅手填归属
      });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    async function loadContracts() {
      let targetPid: number | undefined = typeof watchedPersonId === "number" ? watchedPersonId : undefined;
      if (!targetPid && editing) {
        const keyword = (editing.employee_no || editing.person_name || "").trim();
        if (keyword) {
          try {
            const matched = await hrApi.historicalContractPeople(keyword, controller.signal);
            const exact =
              matched.find(p => editing.employee_no && p.label.includes(editing.employee_no)) ??
              matched.find(p => p.label.includes(editing.person_name));
            targetPid = exact?.id;
          } catch {
            // 静默降级
          }
        }
      }
      if (!targetPid || controller.signal.aborted) {
        if (!controller.signal.aborted) setPersonContracts([]);
        return;
      }
      setContractsLoading(true);
      try {
        const res = await contractScenariosApi.listPersonContracts(targetPid, controller.signal);
        if (!controller.signal.aborted) {
          setPersonContracts((res.items ?? []).filter(item => item.id !== editing?.id));
        }
      } catch {
        if (!controller.signal.aborted) setPersonContracts([]);
      } finally {
        if (!controller.signal.aborted) setContractsLoading(false);
      }
    }
    void loadContracts();
    return () => controller.abort();
  }, [watchedPersonId, editing]);
  const loadPeople = useCallback((signal: AbortSignal) =>
    editing ? Promise.resolve([]) : hrApi.historicalContractPeople(search, signal), [search, editing]);
  const initialSignedLabel = editing?.signed_at ? formatDateTime(editing.signed_at) : "";
  const initialSignedMinutes =
    initialSignedLabel && initialSignedLabel !== "—" ? initialSignedLabel : "";
  const initialSignedValue: Dayjs | null = initialSignedMinutes ? dayjs(initialSignedMinutes) : null;
  const people = useResource(loadPeople, { refreshOnPermissionsChanged: true });
  const saving = useMutation(people.deny);
  function submit(values: Values) {
    const submittedSignedMinutes = formatDateTimeMinutesInput(values.signed_at);
    const signedAt = submittedSignedMinutes
      ? submittedSignedMinutes === initialSignedMinutes && editing?.signed_at
        ? editing.signed_at
        : submittedSignedMinutes.replace(" ", "T") + ":00+08:00"
      : null;
    const fields = {
      contract_type: values.contract_type ?? "",
      contract_number: values.contract_number ?? "",
      contract_form: values.contract_form ?? "",
      affiliation: values.affiliation ?? "",
      company_id: values.company_id ?? null,
      contract_category: values.contract_category ?? null,
      replaces_contract_id: values.replaces_contract_id ?? null,
      terminates_contract_id: values.terminates_contract_id ?? null,
      term_type: values.term_type ?? null,
      starts_on: formatDateInput(values.starts_on),
      ends_on: termType === "open_ended" ? null : formatDateInput(values.ends_on),
      signed_at: signedAt,
      reason: values.reason,
    };
    void saving.run(() => editing
      ? hrApi.updateHistoricalContract(editing.id, {
        ...fields, expected_revision: editing.revision ?? 0, termination_effective_on: formatDateInput(values.termination_effective_on) || undefined,
      }, file)
      : hrApi.addHistoricalContract({ ...fields, person_id: values.person_id, request_key: requestKey }, file), saved);
  }

  return <Modal open title={editing ? "补齐或更正历史合同" : "补录历史合同"} okText={editing ? "保存更正" : "保存补录"}
    confirmLoading={saving.pending} onCancel={() => { if (!saving.pending) close(); }} onOk={() => form.submit()}>
    {saving.error && <Alert type="error" title={saving.error.message} />}
    {people.error && <Alert type="error" title="无法读取人员列表" />}
    <Form form={form} layout="vertical" disabled={saving.pending} onFinish={submit}
      initialValues={editing && {
        contract_type: editing.contract_type, contract_number: editing.contract_number,
        contract_form: editing.contract_form, affiliation: editing.affiliation,
        company_id: editing.company_id ?? undefined,
        contract_category: (editing.contract_category || undefined) as Values["contract_category"],
        replaces_contract_id: editing.replaces_contract_id ?? undefined,
        terminates_contract_id: editing.terminates_contract_id ?? undefined,
        term_type: editing.execution.term_type,
        starts_on: editing.execution.starts_on ? dayjs(editing.execution.starts_on) : null,
        ends_on: (editing.contractual_ends_on ?? editing.execution.ends_on)
          ? dayjs(editing.contractual_ends_on ?? editing.execution.ends_on)
          : null,
        signed_at: initialSignedValue,
        termination_effective_on: editing.execution.termination_effective_on
          ? dayjs(editing.execution.termination_effective_on)
          : null,
      }}>
      {editing ? <Form.Item label="关联人员">{editing.person_name}</Form.Item> : <Form.Item label="关联人员" name="person_id" rules={[{ required: true, message: "请选择人员" }]}>
        <Select aria-label="关联人员" showSearch={{ filterOption: false, onSearch: setSearch }}
          placeholder="搜索姓名或员工编号" loading={people.loading}
          onChange={() => {
            setPersonContracts([]);
            form.setFieldValue("replaces_contract_id", undefined);
            form.setFieldValue("terminates_contract_id", undefined);
          }}
          options={people.data?.map(item => ({ value: item.id, label: item.label }))} />
      </Form.Item>}
      <Form.Item label="合同类型" name="contract_type"><Input maxLength={100} /></Form.Item>
      <Form.Item label="合同分类" name="contract_category">
        <Select allowClear placeholder="按类型自动识别" options={[
          { value: "MAIN", label: "主合同" },
          { value: "AUXILIARY", label: "附属协议（保密/竞业）" },
          { value: "TERMINATION", label: "解除协议" },
          { value: "SPECIAL_CONFIRMATION", label: "专项确认书" },
        ]} />
      </Form.Item>
      <Form.Item label="签约主体公司" name="company_id">
        <Select
          allowClear
          placeholder="选择签约主体公司（用于多主体反查）"
          options={companyOptions.map(c => ({ value: c.id, label: c.name }))}
        />
      </Form.Item>
      <Form.Item label="合同编号" name="contract_number"><Input maxLength={128} /></Form.Item>
      <Space wrap>
        <Form.Item label="合同形式" name="contract_form"><Input maxLength={100} /></Form.Item>
        <Form.Item label="归属" name="affiliation"><Input maxLength={200} /></Form.Item>
      </Space>
      <Form.Item label="替换原主合同（可选）" name="replaces_contract_id">
        <Select
          aria-label="替换原主合同"
          allowClear
          showSearch
          optionFilterProp="label"
          loading={contractsLoading}
          placeholder="先选择关联人员后，下拉选择被替换的原主合同"
          options={[
            ...personContracts.map(c => ({ value: c.id, label: c.label })),
            ...(editing?.replaces_contract_id &&
            !personContracts.some(c => c.id === editing.replaces_contract_id)
              ? [{ value: editing.replaces_contract_id, label: `已关联原合同 #${editing.replaces_contract_id}` }]
              : []),
          ]}
        />
      </Form.Item>
      <Form.Item label="解除原主合同（可选）" name="terminates_contract_id">
        <Select
          aria-label="解除原主合同"
          allowClear
          showSearch
          optionFilterProp="label"
          loading={contractsLoading}
          placeholder="解除协议对应的原主合同，请下拉选择"
          options={[
            ...personContracts.map(c => ({ value: c.id, label: c.label })),
            ...(editing?.terminates_contract_id &&
            !personContracts.some(c => c.id === editing.terminates_contract_id)
              ? [{ value: editing.terminates_contract_id, label: `已关联原合同 #${editing.terminates_contract_id}` }]
              : []),
          ]}
        />
      </Form.Item>
      <Form.Item label="期限类型" name="term_type">
        <Select allowClear placeholder="待核对" options={[
          { value: "fixed", label: "固定期限" }, { value: "open_ended", label: "无固定期限" },
        ]} />
      </Form.Item>
      <Space wrap>
        <Form.Item label="开始日期" name="starts_on">
          <DatePicker format="YYYY-MM-DD" placeholder="选择开始日期" />
        </Form.Item>
        {termType !== "open_ended" && (
          <Form.Item label="截止日期" name="ends_on">
            <DatePicker format="YYYY-MM-DD" placeholder="选择截止日期" />
          </Form.Item>
        )}
      </Space>
      <Form.Item label="实际签署时间（北京时间）" name="signed_at">
        <DatePicker
          showTime={{ format: "HH:mm" }}
          format="YYYY-MM-DD HH:mm"
          style={{ width: "100%" }}
          placeholder="选择实际签署时间"
          disabled={editing?.provider_managed}
        />
      </Form.Item>
      {editing && <Form.Item label="终止生效日（北京时间）" name="termination_effective_on"
        extra="依据已确认材料填写，此日开始结束执行。"
        rules={editing.execution.termination_effective_on ? [{ required: true, message: "请填写已登记的终止生效日" }] : undefined}>
        <DatePicker style={{ width: "100%" }} format="YYYY-MM-DD" placeholder="选择终止生效日" disabled={editing.provider_managed} />
      </Form.Item>}
      {(!editing || editing.can_replace_original) && <Form.Item label="合同原件（PDF）" extra={editing?.has_original ? "选择新文件后，原件的历史版本会保留。" : undefined}>
        <FileUploadButton
          ariaLabel="合同原件"
          accept=".pdf,application/pdf"
          fileName={file?.name}
          placeholder="支持 PDF 文件"
          onClear={() => setFile(undefined)}
          onFileChange={picked => setFile(picked)}
        />
      </Form.Item>}
      <Form.Item label={editing ? "更正依据" : "来源依据"} name="reason" rules={[{ required: true, whitespace: true, message: "请填写依据" }]}>
        <Input.TextArea maxLength={200} />
      </Form.Item>
    </Form>
  </Modal>;
}
