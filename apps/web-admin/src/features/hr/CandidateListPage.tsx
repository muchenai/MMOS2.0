import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { RecruitmentNumberReview } from "./RecruitmentNumberReview";
import { useState } from "react";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { Alert, Button, DatePicker, Form, Input, Modal, Select, Space, Descriptions, Table, Tag, Typography } from "antd";
import type { Key } from "react";
import type { Dayjs } from "dayjs";
import { useResource } from "../projects/useResource";
import { CandidateCopySupplement } from "./CandidateCopySupplement";
import { LocalCandidateTraining } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { hrApi, type LocalTrainingAction, type LocalTrainingRow } from "./api";
import { ApiError } from "../projects/api";
import { candidateSamples, type CandidateSample } from "./candidateSamples";

function trainingStatus(record?: LocalTrainingRow) {
  if (record?.day_two_outcome === "reserve") return "培训储备（历史）";
  if (record?.day_two_outcome === "eliminated") return "旧版培训淘汰（历史）";
  if (record?.day_one_outcome === "eliminated") return "旧版首日淘汰（历史）";
  if (record?.day_two_outcome === "passed" && !record.onboarding_id) return "旧版通过 · 入职待核对";
  return record?.onboarding_id ? "旧版培训通过（历史）" : record?.day_one_passed ? "旧版首日通过（历史）" : "待项目签退";
}

const candidateFilters = [
  ["role", "应聘岗位"],
  ["project", "需求项目"],
  ["trainingStatus", "培训进度"],
] as const;
type CandidateFilter = typeof candidateFilters[number][0];
const loadSampleConfirmations = import.meta.env.DEV
  ? hrApi.candidateSampleConfirmations
  : async () => ({ confirmed_ids: [] as string[] });

type SupplementFilters = { name?: string; arrival?: [Dayjs, Dayjs] };

// 列表和补采弹窗共用候选人的基础字段列。
const candidateColumns = [
  { title: "姓名", dataIndex: "name" },
  { title: "招聘编号", dataIndex: "recruitmentNumber", render: (value: string) => value || "—" },
  { title: "到岗日期", dataIndex: "arrivalDate" },
  { title: "应聘岗位", dataIndex: "role" },
  { title: "部门", dataIndex: "department" },
  { title: "需求项目", dataIndex: "project" },
  { title: "第一天状态", dataIndex: "firstDayStatus" },
];

type SupplementPreviewProps = {
  close: () => void;
  confirmedIds: ReadonlySet<string>;
  confirm: (ids: string[]) => Promise<void>;
};

function SupplementPreview({ close, confirmedIds, confirm }: SupplementPreviewProps) {
  const [result, setResult] = useState<CandidateSample[]>();
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Key[]>([]);

  const [saving, setSaving] = useState(false);

  async function confirmSelection() {
    // 按来源记录标识确认。同名和招聘编号异常的记录仍可分别保留。
    const ids = (result ?? []).filter(row =>
      row.partTime === false && selected.includes(row.id) && !confirmedIds.has(row.id),
    ).map(row => row.id);
    if (!ids.length || saving) return;
    setSaving(true);
    try {
      await confirm(ids);
      setSelected([]);
      setError("");
    } catch {
      setError("补录保存失败，请核对权限或重试。");
    } finally {
      setSaving(false);
    }
  }

  function search({ name, arrival }: SupplementFilters) {
    setSelected([]);
    const candidateName = name?.trim();
    if (!candidateName && !arrival) {
      setError("请至少填写姓名或选择到岗日期区间。");
      setResult(undefined);
      return;
    }
    // 将日期转为统一格式，按包含首尾日期的区间筛选。
    const start = arrival?.[0].format("YYYY-MM-DD");
    const end = arrival?.[1].format("YYYY-MM-DD");
    setError("");
    setResult(candidateSamples.filter(row =>
      (!candidateName || row.name === candidateName)
      && (!start || !end || (row.arrivalDate >= start && row.arrivalDate <= end)),
    ));
  }

  return <Modal open title="补录候选人" width={1080} onCancel={close} footer={[
    <Button key="close" onClick={close}>关闭</Button>,
    <Button key="confirm" type="primary" disabled={!selected.length} loading={saving} onClick={confirmSelection}>确认补录</Button>,
  ]}>
    <Form<SupplementFilters> layout="vertical" onFinish={search}>
      <FilterPanel>
        <Form.Item name="name" label="姓名">
          <Input placeholder="请输入完整姓名" allowClear />
        </Form.Item>
        <Form.Item name="arrival" label="到岗日期区间">
          <DatePicker.RangePicker placeholder={["开始日期", "结束日期"]} />
        </Form.Item>
        <Form.Item label=" ">
          <Button type="primary" htmlType="submit">查询</Button>
        </Form.Item>
      </FilterPanel>
    </Form>
    {error && <Alert type="error" title={error} showIcon />}
    {result && <Table<CandidateSample> rowKey="id" dataSource={result} scroll={{ x: 980 }}
      rowSelection={{
        selectedRowKeys: selected,
        onChange: setSelected,
        getCheckboxProps: row => ({ disabled: row.partTime !== false || confirmedIds.has(row.id) }),
      }}
      locale={{ emptyText: "没有匹配的候选人" }}
      pagination={{ pageSize: 10, showSizeChanger: false }}
      columns={[...candidateColumns, {
        title: "核对结果",
        key: "outcome",
        render: (_, row) => {
          // 先判断岗位分流，再核对内部候选人的招聘编号。
          if (row.partTime === null) return <Tag color="orange">岗位待核对</Tag>;
          if (row.partTime) return <Tag color="blue">兼职分流</Tag>;
          if (!row.recruitmentNumber) return <Tag color="orange">招聘编号缺失</Tag>;
          if (candidateSamples.some(sample => sample.id !== row.id && sample.recruitmentNumber === row.recruitmentNumber)) {
            return <Tag color="orange">招聘编号重复</Tag>;
          }
          return <Tag color="green">可补录</Tag>;
        },
      }, {
        title: "补录状态",
        key: "supplementStatus",
        render: (_, row) => confirmedIds.has(row.id) || row.id.startsWith("imported-") ? <Tag color="green">已补录</Tag> : "待补录",
      }]} />}
  </Modal>;
}

export function CandidateListPage({ canViewExternalPeople = false, canImportCandidates = true }: {
  canViewExternalPeople?: boolean;
  canImportCandidates?: boolean;
} = {}) {
  const params = new URLSearchParams(window.location.search);
  const initialSearch = params.get("recruitment_number")?.trim() ?? "";
  const onboardingId = params.get("onboarding_id");
  const [search, setSearch] = useState(initialSearch);
  const [searchInput, setSearchInput] = useState(initialSearch);
  const [filters, setFilters] = useState<Partial<Record<CandidateFilter, string>>>({});
  const [page, setPage] = useState(1);
  const [supplementOpen, setSupplementOpen] = useState(false);
  const [selected, setSelected] = useState<CandidateSample>();
  const [busy, setBusy] = useState(false);
  const [operationError, setOperationError] = useState("");
  const [numberDraft, setNumberDraft] = useState<string>();
  const [numberReviewOpen, setNumberReviewOpen] = useState(false);
  const [scopeCandidateId, setScopeCandidateId] = useState<number>();
  const [materialId, setMaterialId] = useState<number>();
  const [materialsLink, setMaterialsLink] = useState<{ candidateId: number; url: string }>();
  const training = useResource(hrApi.localTrainingCandidates, { preserveDataOnReload: true, refreshOnPermissionsChanged: true });
  const [copyOpen, setCopyOpen] = useState(false);
  const [directTraining, setDirectTraining] = useState<{ id: number; name: string }>();
  const state = useResource(loadSampleConfirmations);
  const showSamples = import.meta.env.DEV && Boolean(state.data);
  const [savedIds, setSavedIds] = useState<string[]>([]);
  const confirmedIds = new Set([...(state.data?.confirmed_ids ?? []), ...savedIds]);

  async function confirm(ids: string[], recruitmentNumber?: string) {
    // 保存成功后使用服务端返回的记录更新页面。
    const response = await (recruitmentNumber ? hrApi.confirmCandidateSamples(ids, recruitmentNumber) : hrApi.confirmCandidateSamples(ids));
    setSavedIds(response.confirmed_ids);
    training.reload();
  }

  // 列表支持按姓名或招聘编号搜索，补采弹窗使用独立条件。
  const imported = (training.data ?? []).filter(row => !row.source_record_id.startsWith("local-candidate-sample:"))
    .map(row => ({
      id: `imported-${row.id}`, name: row.name || "姓名待补充", recruitmentNumber: row.recruitment_number ?? "",
      arrivalDate: row.arrival_date || "—", department: row.department || "—", project: row.project || "—",
      role: row.role || "—", firstDayStatus: row.first_day_status || "—", partTime: false,
    }));
  const trainingByCandidate = new Map((training.data ?? []).map(record => [
    record.source_record_id.startsWith("local-candidate-sample:")
      ? record.source_record_id.slice("local-candidate-sample:".length)
      : `imported-${record.id}`,
    record,
  ]));
  const candidates = [...imported, ...(showSamples ? candidateSamples : [])].map(row => {
    const record = trainingByCandidate.get(row.id);
    return {
      ...row,
      recruitmentNumber: record ? record.recruitment_number ?? "" : row.recruitmentNumber,
      trainingStatus: row.partTime === true ? "兼职分流" : row.partTime === null ? "岗位待核对"
        : record ? trainingStatus(record) : "待补录",
    };
  });
  const rows = candidates.filter(row =>
    (row.name.includes(search) || row.recruitmentNumber.toLowerCase().includes(search.toLowerCase()))
    && candidateFilters.every(([key]) => !filters[key] || row[key] === filters[key]),
  );
  // 同一招聘编号出现在多条记录时，先由人事核实来源，不允许直接办理。
  const numberCounts = new Map<string, number>();
  for (const row of candidates) {
    const number = row.recruitmentNumber.trim();
    if (number) numberCounts.set(number, (numberCounts.get(number) ?? 0) + 1);
  }
  const repeatedNumbers = new Set([...numberCounts].filter(([, count]) => count > 1).map(([number]) => number));
  const active = selected ? trainingByCandidate.get(selected.id) : undefined;
  const selectedNumber = active ? active.recruitment_number : selected?.recruitmentNumber;
  const hasRepeatedNumber = Boolean(selectedNumber && repeatedNumbers.has(selectedNumber.trim()));
  const candidateNotice = selected?.partTime === true ? {
    title: "兼职候选人", description: "该候选人按兼职流程办理，内部员工的培训评定和入职清单不适用。",
    type: "info" as const,
  } : selected?.partTime === null ? {
    title: "应聘岗位待核对", description: "请先核对招聘来源中的应聘岗位，再确定办理流程。",
    type: "warning" as const,
  } : selected && !selectedNumber ? {
    title: "招聘编号未填写", description: "请核对招聘来源，再补录该候选人的招聘编号。",
    type: "warning" as const,
  } : hasRepeatedNumber ? {
    title: "招聘编号需核对", description: "候选人列表中出现了相同编号，请先核实记录来源。",
    type: "warning" as const,
  } : active?.can_edit && !active.onboarding_id &&
    active.day_one_outcome !== "eliminated" && !active.number_verified ? {
      title: "旧版招聘编号待核验", description: "旧版培训记录保留为历史；新培训请先完成 2.14 项目签退匹配。",
      type: "info" as const,
    } : undefined;
  const openAssessment = (row: CandidateSample, record: LocalTrainingRow) => {
    setDirectTraining({ id: record.id, name: row.name === record.source_record_id ? "姓名待核对" : row.name });
  };
  const currentPage = Math.min(page, Math.max(1, Math.ceil(rows.length / 10)));

  async function issueMaterialsLink(candidateId: number) {
    if (busy) return;
    setBusy(true);
    setOperationError("");
    try {
      const link = await hrApi.issueOnboardingMaterialsLink(candidateId);
      setMaterialsLink({ candidateId, url: new URL(link.path, window.location.origin).href });
    } catch (error) {
      setOperationError(error instanceof ApiError ? error.message : "无法生成入职资料链接。");
    } finally {
      setBusy(false);
    }
  }

  async function operate(action?: LocalTrainingAction["action"], recruitmentNumber?: string) {
    if (!selected || busy) return;
    setBusy(true);
    setOperationError("");
    try {
      if (action && active) {
        await hrApi.recordLocalTrainingAction(active.id, { action, ...(recruitmentNumber ? { recruitment_number: recruitmentNumber } : {}) });
        setNumberDraft(undefined);
        setNumberReviewOpen(false);
        training.reload();
      } else if (!action || recruitmentNumber) {
        await confirm([selected.id], recruitmentNumber);
        setNumberDraft(undefined);
      }
    } catch (error) {
      setOperationError(error instanceof ApiError ? error.message : "操作失败，请核对招聘编号或当前账号权限。");
    } finally {
      setBusy(false);
    }
  }

  // 兼职、岗位待核对按各自流程只能查看；内部候选人的招聘编号重复时也只给查看，
  // 避免带着重复编号继续生成入职资料链接或核对培训归属。
  const isViewOnly = (row: CandidateSample) => row.partTime !== false
    ? Boolean(row.recruitmentNumber)
    : Boolean(row.recruitmentNumber.trim()) && repeatedNumbers.has(row.recruitmentNumber.trim());
  const operationColumn = {
    title: "操作", key: "actions", width: 124, fixed: "right" as const,
    render: (_: unknown, row: CandidateSample) => <Button type="link" aria-label={`${isViewOnly(row) ? "查看" : "办理"} ${row.name}`}
      style={{ height: "auto", padding: 0, lineHeight: "inherit", verticalAlign: "top" }}
      onClick={() => { setOperationError(""); setNumberDraft(undefined); setNumberReviewOpen(false); setSelected(row); }}>{isViewOnly(row) ? "查看" : "办理"}</Button>,
  };

  return <EntityListPage title="候选人库"
    filters={<FilterPanel>
      <Input.Search aria-label="搜索候选人" placeholder="姓名或招聘编号" allowClear
        value={searchInput} onChange={event => setSearchInput(event.target.value)}
        onSearch={value => { setSearch(value.trim()); setPage(1); }} />
      {candidateFilters.map(([key, label]) => <Select key={key} aria-label={`筛选${label}`} placeholder={label}
        allowClear style={{ minWidth: 132 }} value={filters[key]}
        options={[...new Set(candidates.map(row => row[key]))].filter(value => value !== "—").map(value => ({ value, label: value }))}
        onChange={value => { setFilters(previous => ({ ...previous, [key]: value })); setPage(1); }} />)}
      <Button onClick={() => { setSearchInput(""); setSearch(""); setFilters({}); setPage(1); }}>重置筛选</Button>
    </FilterPanel>}
    actions={<Space wrap>
      {onboardingId && /^[1-9]\d*$/.test(onboardingId) &&
        <Button href={`/hr/onboarding/${onboardingId}`}>返回入职办理</Button>}
      {canImportCandidates && <>
        <Button onClick={() => setCopyOpen(true)}>从文件导入</Button>
        {showSamples && <Button type="primary" onClick={() => setSupplementOpen(true)}>补录候选人</Button>}
      </>}
    </Space>}>
    {training.error && <Alert type="error" title="无法读取候选人记录"
      action={<Button onClick={training.reload}>重试</Button>} />}
    {import.meta.env.DEV && state.error && <Alert type="error" title="无法读取补录记录"
      action={<Button onClick={state.reload}>重试</Button>} />}
    <Table<typeof candidates[number]> sticky rowKey="id" bordered dataSource={rows} columns={[...candidateColumns, {
      title: "培训进度", dataIndex: "trainingStatus", width: 135,
    }, {
      title: "补录状态",
      key: "supplementStatus",
      width: 104,
      render: (_, row) => confirmedIds.has(row.id) || row.id.startsWith("imported-") ? <Tag color="green">已补录</Tag> : "待补录",
    }, operationColumn]}
      loading={training.loading} locale={{ emptyText: "暂无候选人记录" }}
      scroll={{ x: 1050 }} pagination={{ current: currentPage, pageSize: 10, showSizeChanger: false, onChange: setPage }} />
    {selected && <Modal open title={`${isViewOnly({ ...selected, recruitmentNumber: selectedNumber ?? "" }) ? "查看" : "办理"} · ${selected.name}`} onCancel={() => { if (!busy) setSelected(undefined); }} footer={null}>
      <Descriptions column={1} items={[
        { key: "number", label: "招聘编号", children: selectedNumber ||
          <Space wrap><span>未填写</span><a href="/recruitment-requests">去招聘页面</a></Space> },
        ...(active && selected.id.startsWith("imported-") ? [{
          key: "source", label: "来源记录", children: active.source_record_id,
        }] : []),
        { key: "role", label: "应聘岗位", children: selected.role },
        { key: "sourceStatus", label: "来源第一天状态", children: selected.firstDayStatus },
        { key: "project", label: "需求项目", children: selected.project },
        { key: "training", label: "培训进度",
          children: candidates.find(row => row.id === selected.id)?.trainingStatus ?? trainingStatus(active) },
        ...(active?.reserve_requirement ? [{ key: "reserve", label: "分流要求", children: active.reserve_requirement }] : []),
      ]} />
      {active?.training_subsidy && <TrainingSubsidySummary subsidy={active.training_subsidy}
        candidateId={active.id} reload={training.reload} busy={busy || training.loading} />}
      {(operationError || training.error) && <Alert type="error" title={operationError || "无法读取培训进度"} />}
      {candidateNotice && <Alert showIcon {...candidateNotice}
        action={selected.partTime === true && canViewExternalPeople &&
          <Button size="small" href="/external-people">去外部人员库</Button>} />}
      <Space wrap>
        {!selectedNumber && (active ? (active.can_verify_number ?? active.can_edit) : canImportCandidates) && numberDraft === undefined && <Button type="primary" disabled={busy || training.loading}
          onClick={() => { setOperationError(""); setNumberDraft(""); }}>补录招聘编号</Button>}
        {canImportCandidates && !selected.id.startsWith("imported-") && selected.partTime === false && state.data && !active &&
          <Button type="primary" loading={busy} onClick={() => void operate()}>
            {confirmedIds.has(selected.id) ? "读取已补录记录" : "确认补录"}
          </Button>}
        {active?.can_edit && !active.onboarding_id && active.day_one_outcome !== "eliminated" &&
          (active.can_verify_number ?? active.can_edit) && active.recruitment_number &&
          (!active.number_verified || active.day_two_outcome === "passed") && <Button disabled={busy || training.loading}
            onClick={() => { setOperationError(""); setNumberReviewOpen(true); }}>核验招聘编号</Button>}
        {active && <Button disabled={busy || training.loading}
          onClick={() => openAssessment(selected, active)}>
          {active.can_correct ? "查看并更正历史记录" : "查看培训历史"}
        </Button>}
        {active?.material_intake_id && <Button onClick={() => setMaterialId(active.material_intake_id ?? undefined)}>
          查看入职资料
        </Button>}
        {active?.can_verify_number && active.number_verified && !active.material_intake_id && !hasRepeatedNumber &&
          <Button loading={busy} onClick={() => void issueMaterialsLink(active.id)}>生成入职资料链接</Button>}
        {active?.can_assign_scope && !hasRepeatedNumber && <Button disabled={training.loading}
          onClick={() => setScopeCandidateId(active.id)}>核对培训归属</Button>}
        {active?.onboarding_id && <a href={`/hr/onboarding/${active.onboarding_id}`}>查看入职清单</a>}
      </Space>
      {materialsLink && active?.id === materialsLink.candidateId && active.can_verify_number && !hasRepeatedNumber && <Alert
        type="success" title="入职资料链接"
        description={<Typography.Paragraph copyable={{ text: materialsLink.url }} ellipsis>
          {materialsLink.url}
        </Typography.Paragraph>} />}
      {numberReviewOpen && (active?.can_verify_number ?? active?.can_edit) && active?.recruitment_number && !active.onboarding_id &&
        <RecruitmentNumberReview number={active.recruitment_number} busy={busy || training.loading}
          onCancel={() => setNumberReviewOpen(false)} onConfirm={() => void operate("verify")} />}
      {numberDraft !== undefined && !selectedNumber && (active ? (active.can_verify_number ?? active.can_edit) : canImportCandidates) && <Form layout="vertical"
        onFinish={() => { if (numberDraft.trim() && !training.loading) void operate("verify", numberDraft.trim()); }}>
        <Form.Item label="招聘编号" htmlFor="candidate-recruitment-number">
          <Input id="candidate-recruitment-number" value={numberDraft} maxLength={128} disabled={busy}
            placeholder="填写已核对的招聘编号" onChange={event => setNumberDraft(event.target.value)} />
        </Form.Item>
        <Space>
          <Button type="primary" htmlType="submit" loading={busy} disabled={!numberDraft.trim() || training.loading}>保存并核验</Button>
          <Button disabled={busy} onClick={() => { setNumberDraft(undefined); setOperationError(""); }}>取消补录</Button>
        </Space>
      </Form>}
    </Modal>}
    {scopeCandidateId !== undefined && active?.id === scopeCandidateId && active.can_assign_scope &&
      <TrainingScopeDialog candidate={active} close={() => setScopeCandidateId(undefined)}
        saved={() => { setScopeCandidateId(undefined); training.reload(); }} />}
    {materialId !== undefined && active?.material_intake_id === materialId &&
      <SubmittedMaterialDialog intakeId={materialId} close={() => setMaterialId(undefined)} />}
    {directTraining && <LocalCandidateTraining candidateId={directTraining.id} candidateName={directTraining.name}
      close={() => { setDirectTraining(undefined); training.reload(); }} />}
    {copyOpen && <CandidateCopySupplement close={() => setCopyOpen(false)}
      onApplied={() => { setPage(1); training.reload(); }} />}
    {supplementOpen && <SupplementPreview close={() => setSupplementOpen(false)} confirmedIds={confirmedIds} confirm={confirm} />}
  </EntityListPage>;
}
