import { useState } from "react";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { Alert, Button, DatePicker, Form, Input, Modal, Select, Space, Descriptions, Table, Tag } from "antd";
import type { Key } from "react";
import type { Dayjs } from "dayjs";
import { useResource } from "../projects/useResource";
import { CandidateCopySupplement } from "./CandidateCopySupplement";
import { LocalCandidateTraining } from "./LocalCandidateTraining";
import { hrApi, type LocalTrainingAction, type LocalTrainingRow } from "./api";
import { ApiError } from "../projects/api";
import { candidateSamples, type CandidateSample } from "./candidateSamples";

function trainingStatus(record?: LocalTrainingRow) {
  if (record?.day_two_outcome === "reserve") return "培训储备";
  if (record?.day_two_outcome === "eliminated") return "次日淘汰";
  if (record?.day_one_outcome === "eliminated") return "首日淘汰";
  return record?.onboarding_id ? "两天通过" : record?.day_one_passed ? "首日通过" : "待评定";
}

const candidateFilters = [
  ["role", "应聘岗位"],
  ["project", "需求项目"],
  ["trainingStatus", "培训进度"],
] as const;
type CandidateFilter = typeof candidateFilters[number][0];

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

export function CandidateListPage() {
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [filters, setFilters] = useState<Partial<Record<CandidateFilter, string>>>({});
  const [page, setPage] = useState(1);
  const [supplementOpen, setSupplementOpen] = useState(false);
  const [selected, setSelected] = useState<CandidateSample>();
  const [busy, setBusy] = useState(false);
  const [operationError, setOperationError] = useState("");
  const [numberDraft, setNumberDraft] = useState<string>();
  const training = useResource(hrApi.localTrainingCandidates, { preserveDataOnReload: true });
  const [copyOpen, setCopyOpen] = useState(false);
  const [directTraining, setDirectTraining] = useState<{ id: number; name: string }>();
  const state = useResource(hrApi.candidateSampleConfirmations);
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
      id: `imported-${row.id}`, name: row.source_record_id, recruitmentNumber: row.recruitment_number ?? "",
      arrivalDate: "—", department: "—", project: "—", role: "—", firstDayStatus: "—", partTime: false,
    }));
  const trainingByCandidate = new Map((training.data ?? []).map(record => [
    record.source_record_id.startsWith("local-candidate-sample:")
      ? record.source_record_id.slice("local-candidate-sample:".length)
      : `imported-${record.id}`,
    record,
  ]));
  const candidates = [...candidateSamples, ...imported].map(row => {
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
  const active = selected ? trainingByCandidate.get(selected.id) : undefined;
  const selectedNumber = active ? active.recruitment_number : selected?.recruitmentNumber;
  const canAssess = (record?: LocalTrainingRow) =>
    record?.can_edit && !record.onboarding_id && !record.day_two_outcome &&
    record.day_one_outcome !== "eliminated" && !training.error;
  const openAssessment = (row: CandidateSample, record: LocalTrainingRow) => {
    setDirectTraining({ id: record.id, name: row.name === record.source_record_id ? "姓名待核对" : row.name });
  };
  const currentPage = Math.min(page, Math.max(1, Math.ceil(rows.length / 10)));

  async function operate(action?: LocalTrainingAction["action"], recruitmentNumber?: string) {
    if (!selected || busy) return;
    setBusy(true);
    setOperationError("");
    try {
      if (action && active) {
        await hrApi.recordLocalTrainingAction(active.id, { action, ...(recruitmentNumber ? { recruitment_number: recruitmentNumber } : {}) });
        setNumberDraft(undefined);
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

  const operationColumn = {
    title: "操作", key: "actions", width: 124, fixed: "right" as const,
    render: (_: unknown, row: CandidateSample) => <Button type="link" aria-label={`办理 ${row.name}`}
      style={{ height: "auto", padding: 0, lineHeight: "inherit", verticalAlign: "top" }}
      onClick={() => { setOperationError(""); setNumberDraft(undefined); setSelected(row); }}>办理</Button>,
  };

  return <EntityListPage title="候选人库" description="本地测试数据"
    filters={<FilterPanel>
      <Input.Search aria-label="搜索候选人" placeholder="姓名或招聘编号" allowClear
        value={searchInput} onChange={event => setSearchInput(event.target.value)}
        onSearch={value => { setSearch(value.trim()); setPage(1); }} />
      {candidateFilters.map(([key, label]) => <Select key={key} aria-label={`筛选${label}`} placeholder={label}
        allowClear style={{ minWidth: 132 }} value={filters[key]}
        options={[...new Set(candidates.map(row => row[key]))].filter(value => value !== "—").map(value => ({ value, label: value }))}
        onChange={value => { setFilters(previous => ({ ...previous, [key]: value })); setPage(1); }} />)}
      <Button onClick={() => { setSearchInput(""); setSearch(""); setFilters({}); setPage(1); }}>重置筛选</Button>
      <Button type="primary" disabled={!state.data} onClick={() => setSupplementOpen(true)}>补录候选人</Button>
      <Button onClick={() => setCopyOpen(true)}>从文件导入</Button>

    </FilterPanel>}>
    {state.error && <Alert type="error" title="无法读取补录记录"
      action={<Button onClick={state.reload}>重试</Button>} />}
    <Table<typeof candidates[number]> rowKey="id" bordered dataSource={rows} columns={[...candidateColumns, {
      title: "培训进度", dataIndex: "trainingStatus", width: 165,
      render: (status: string, row) => {
        const record = trainingByCandidate.get(row.id);
        return <Space size="small" wrap>
          <span>{status}</span>
          {record?.onboarding_id && <a href={`/hr/onboarding/${record.onboarding_id}`}>查看入职清单</a>}
          {record && canAssess(record) &&
            <Button type="link" disabled={training.loading}
              style={{ height: "auto", padding: 0, lineHeight: "inherit" }}
              onClick={() => openAssessment(row, record)}>去评定</Button>}
        </Space>;
      },
    }, {
      title: "补录状态",
      key: "supplementStatus",
      width: 104,
      render: (_, row) => confirmedIds.has(row.id) || row.id.startsWith("imported-") ? <Tag color="green">已补录</Tag> : "待补录",
    }, operationColumn]}
      scroll={{ x: 1050 }} pagination={{ current: currentPage, pageSize: 10, showSizeChanger: false, onChange: setPage }} />
    {selected && <Modal open title={`办理 · ${selected.name}`} onCancel={() => { if (!busy) setSelected(undefined); }} footer={null}>
      <Descriptions column={1} items={[
        { key: "number", label: "招聘编号", children: selectedNumber ||
          <Space wrap><span>未填写</span><a href="/recruitment-requests">去招聘页面</a></Space> },
        { key: "role", label: "应聘岗位", children: selected.role },
        { key: "sourceStatus", label: "来源第一天状态", children: selected.firstDayStatus },
        { key: "project", label: "需求项目", children: selected.project },
        { key: "training", label: "培训进度", children: <Space wrap>
          <span>{candidates.find(row => row.id === selected.id)?.trainingStatus ?? trainingStatus(active)}</span>
          {active && canAssess(active) && <Button type="link" disabled={busy || training.loading}
            style={{ height: "auto", padding: 0, lineHeight: "inherit" }}
            onClick={() => openAssessment(selected, active)}>去评定</Button>}
        </Space> },
        ...(active?.subsidy_days != null ? [{ key: "subsidy", label: "培训补贴",
          children: `${active.subsidy_days} 天 · 应发 ${active.subsidy_amount} 元` }] : []),
        ...(active?.reserve_requirement ? [{ key: "reserve", label: "分流要求", children: active.reserve_requirement }] : []),
      ]} />
      {(operationError || training.error) && <Alert type="error" title={operationError || "无法读取培训进度"} />}
      {active?.can_edit && !active.onboarding_id && !active.day_two_outcome && active.day_one_outcome !== "eliminated" &&
        !active.number_verified && <Alert type="info" showIcon
          title={!active.recruitment_number
            ? "缺少招聘编号，请核对招聘来源后在这里补录。"
            : "请先核验招聘编号，再登记次日通过。"} />}
      <Space wrap>
        {!selectedNumber && numberDraft === undefined && <Button type="primary" disabled={busy || training.loading}
          onClick={() => { setOperationError(""); setNumberDraft(""); }}>补录招聘编号</Button>}
        {!selected.id.startsWith("imported-") && selected.partTime === false && state.data && !active &&
          <Button type="primary" loading={busy} onClick={() => void operate()}>
            {confirmedIds.has(selected.id) ? "读取已补录记录" : "确认补录"}
          </Button>}
        {selected.partTime !== false && <Tag>{selected.partTime ? "兼职分流" : "岗位待核对"}</Tag>}
        {active?.can_edit && !active.onboarding_id && !active.day_two_outcome && active.day_one_outcome !== "eliminated" && <>
          {!active.number_verified && active.recruitment_number && <Button disabled={busy || training.loading}
            onClick={() => void operate("verify")}>核验招聘编号</Button>}
          {!active.day_one_passed && <Button disabled={busy || training.loading}
            onClick={() => void operate("day_one")}>首日通过</Button>}
          {active.day_one_passed && active.can_create_onboarding && <Button disabled={busy || training.loading || !active.number_verified}
            onClick={() => void operate("day_two")}>次日通过</Button>}
        </>}
        {active?.onboarding_id && <a href={`/hr/onboarding/${active.onboarding_id}`}>查看入职清单</a>}
      </Space>
      {numberDraft !== undefined && !selectedNumber && <Form layout="vertical"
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
    {directTraining && <LocalCandidateTraining candidateId={directTraining.id} candidateName={directTraining.name}
      close={() => { setDirectTraining(undefined); training.reload(); }} />}
    {copyOpen && <CandidateCopySupplement close={() => { setCopyOpen(false); training.reload(); }} />}
    {supplementOpen && <SupplementPreview close={() => setSupplementOpen(false)} confirmedIds={confirmedIds} confirm={confirm} />}
  </EntityListPage>;
}
