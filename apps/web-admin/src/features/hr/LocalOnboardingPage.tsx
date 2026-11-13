import { useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ApiError } from "../projects/api";
import { hrApi, type LocalContractAction, type LocalOnboardingRow, type LocalRegistrationInput } from "./api";

const labels = { pending: "待开通", created: "已创建、待激活", activated: "已激活" };
const contractLabels = { unknown: "待确认", unsigned: "签署中", signed: "已签署" };
const contractOptions = Object.entries(contractLabels).map(([value, label]) => ({ value, label }));
const processingOptions = ["办理中", "待签合同", "已完成"];

function processingStatus(row: LocalOnboardingRow) {
  if (row.registration_completed) return row.contract_status === "signed" ? "已完成" : "待签合同";
  return "办理中";
}
const blockerLabels: Record<string, string> = {
  abandoned: "已判定放弃入职",
  exited: "已退出",
  training: "培训结果待确认",
  hiring_intent: "入职意愿待确认",
  account_activation: "企业飞书账号未激活",
  personal_data: "入职资料待核验",
  identity: "身份待核验",
  department: "部门待确认",
  position: "岗位待确认",
  work_location: "工作地点待确认",
  manager: "直属经理待确认",
};

function nextStep(row: LocalOnboardingRow) {
  if (row.account.abandoned_at) return "请核对放弃入职记录及后续退出处理。";
  if (row.registration_completed) {
    if (row.contract_status === "signed") return "入职办理已完成，可到人员主库查看档案。";
    if (row.contract_launch.status === "needs_review") return "人员已建档，合同发起结果待核对。请先确认签署任务是否已生成。";
    return "人员已建档，请在下方合同区跟进签署。";
  }
  const pending = [];
  if (!row.hiring_confirmed) pending.push("确认入职意愿");
  if (row.account.status === "pending") pending.push("开通飞书账号");
  if (row.account.status === "created") pending.push("确认飞书账号已激活");
  if (!row.recruitment_link_verified) pending.push("核对招聘编号关联");
  return pending.length
    ? `建档前请完成${pending.join("、")}。`
    : "请在下方核对本人资料和任职信息，再写入人员主库。";
}
const formatTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "short", timeStyle: "medium", timeZone: "Asia/Shanghai",
});
const blockerGroups = [
  { label: "本人资料与身份", codes: ["personal_data", "identity"] },
  { label: "任职信息", codes: ["department", "position", "work_location", "manager"] },
  { label: "其他待核对项", codes: ["abandoned", "exited", "training", "hiring_intent", "account_activation"] },
];
const materialCodes = new Set(blockerGroups.slice(0, 2).flatMap(group => group.codes));
const materialStatuses = ["齐全", "有待核验项", "关联待核对"] as const;

function materialsStatus(row: LocalOnboardingRow) {
  if (!row.recruitment_link_verified) return "关联待核对";
  return row.registration_blockers.some(code => materialCodes.has(code)) ? "有待核验项" : "齐全";
}

export function LocalOnboardingPage({ initialId, onCloseInitial }: { initialId?: number; onCloseInitial?: () => void }) {
  const state = useResource(hrApi.localOnboardingAccounts, { refreshOnPermissionsChanged: true });
  const [query, setQuery] = useState("");
  const [contractFilter, setContractFilter] = useState<LocalOnboardingRow["contract_status"]>();
  const [projectFilter, setProjectFilter] = useState<string>();
  const [processingFilter, setProcessingFilter] = useState<string>();
  const [materialsFilter, setMaterialsFilter] = useState<string>();
  const [selectedId, setSelectedId] = useState(initialId);
  const selected = state.data?.find(row => row.id === selectedId);
  const [pendingId, setPendingId] = useState<number>();
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const [error, setError] = useState("");

  async function register(row: LocalOnboardingRow, values: LocalRegistrationInput) {
    if (pendingId !== undefined) return;
    setPendingId(row.id);
    setError("");
    try {
      await hrApi.registerLocalOnboardingPerson(row.id, values);
      setRegistrationOpen(false);
      state.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "建档失败，请核对资料后重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  async function simulate(row: LocalOnboardingRow, action?: boolean | LocalContractAction | "check_timeout" | "confirm_hiring" | "verify_materials") {
    setPendingId(row.id);
    setError("");
    try {
      if (action === undefined) {
        await hrApi.simulateLocalOnboardingAccount(row.id, row.account.status === "pending" ? "create" : "activate");
      } else if (action === "check_timeout" || action === "confirm_hiring" || action === "verify_materials") {
        await hrApi.simulateLocalOnboardingAccount(row.id, action);
      } else if (typeof action === "boolean") {
        await hrApi.simulateLocalContractReceipt(row.id, action);
      } else {
        await hrApi.simulateLocalContractLaunch(row.id, action);
      }
      state.reload();
    } catch {
      setError("模拟操作失败，请刷新清单后重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  const disabled = state.loading || pendingId !== undefined;
  const checks = { continue: "可继续办理", review: "账号信息待核对", abandoned: "已判定放弃入职" };
  const time = (value?: string | null) => value ? formatTime.format(new Date(value)) : "—";
  const registrationStatus = (row: LocalOnboardingRow) => row.account.abandoned_at
    ? "已判定放弃入职"
    : row.registration_blockers.length ? `${row.registration_blockers.length} 项待核对` : "条件齐全";
  const search = query.trim().toLowerCase();
  const projects = [...new Set((state.data ?? []).flatMap(row => row.project ? [row.project] : []))].sort();
  const visibleRows = (state.data ?? []).filter(row =>
    (!search || [row.person_name, row.recruitment_number, row.employee_no]
      .some(value => value?.toLowerCase().includes(search)) || String(row.id) === search) &&
    (!contractFilter || row.contract_status === contractFilter) &&
    (!projectFilter || row.project === projectFilter) &&
    (!processingFilter || processingStatus(row) === processingFilter) &&
    (!materialsFilter || materialsStatus(row) === materialsFilter ||
      (row.recruitment_link_verified && row.registration_blockers.includes(materialsFilter))));
  const hasFilters = Boolean(search || contractFilter || projectFilter || processingFilter || materialsFilter);

  return <EntityListPage title="入职清单" description="本地测试数据" filters={<FilterPanel
    onClear={hasFilters ? () => {
      setQuery("");
      setContractFilter(undefined);
      setProjectFilter(undefined);
      setProcessingFilter(undefined);
      setMaterialsFilter(undefined);
    } : undefined}>
    <Input allowClear aria-label="搜索姓名或编号" placeholder="姓名或编号"
      value={query} onChange={event => setQuery(event.target.value)} />
    <Select allowClear aria-label="办理状态" placeholder="办理状态" style={{ width: 130 }}
      value={processingFilter} options={processingOptions.map(value => ({ value }))} onChange={setProcessingFilter} />
    <Select allowClear aria-label="合同签署情况" placeholder="合同签署情况" style={{ width: 160 }}
      value={contractFilter} options={contractOptions} onChange={setContractFilter} />
    <Select allowClear aria-label="资料完整情况" placeholder="资料完整情况" style={{ width: 170 }}
      value={materialsFilter} onChange={setMaterialsFilter} options={[
        { label: "资料状态", options: materialStatuses.map(value => ({ value })) },
        ...blockerGroups.slice(0, 2).map(group => ({
          label: group.label, options: group.codes.map(value => ({ value, label: blockerLabels[value] })),
        })),
      ]} />
    <Select allowClear aria-label="需求项目" placeholder="需求项目" style={{ width: 160 }}
      value={projectFilter} options={projects.map(value => ({ value }))} onChange={setProjectFilter} />
    <Button loading={state.loading} onClick={state.reload}>刷新</Button>
    {!state.loading && !state.error && <Typography.Text type="secondary">共 {visibleRows.length} 条</Typography.Text>}
  </FilterPanel>}>
    {state.error && <Alert type="error" title="无法读取入职清单" />}
    <Table<LocalOnboardingRow> rowKey="id" loading={state.loading} size="middle"
      dataSource={visibleRows} locale={{ emptyText: hasFilters ? "没有符合条件的入职记录" : "暂无本地入职清单" }} columns={[
        { title: "姓名", dataIndex: "person_name", render: value => value || "—" },
        { title: "招聘编号", dataIndex: "recruitment_number", render: value => value || "—" },
        { title: "需求项目", dataIndex: "project", render: value => value || "—" },
        { title: "培训通过日期", dataIndex: "training_passed_date", render: value => value || "—" },
        { title: "办理状态", render: (_, row) => <Tag>{processingStatus(row)}</Tag> },
        { title: "飞书账号", render: (_, row) => <Tag color={row.account.status === "activated" ? "green" : undefined}>{labels[row.account.status]}</Tag> },
        { title: "资料完整情况", render: (_, row) => {
          const status = materialsStatus(row);
          return <Tag color={status === "齐全" ? "green" : "orange"}>{status}</Tag>;
        } },
        { title: "建档结果", render: (_, row) => row.registration_completed
          ? <Tag color="green">已建档</Tag>
          : <Tag color={row.account.abandoned_at ? "red" : "orange"}>{registrationStatus(row)}</Tag> },
        { title: "合同签署", render: (_, row) => <Tag color={row.contract_status === "signed" ? "green" : undefined}>
          {contractLabels[row.contract_status]}
        </Tag> },
        { title: "操作", width: 96, render: (_, row) => <Button type="link"
          aria-label={`办理入职清单 ${row.id}`}
          onClick={() => { setError(""); setSelectedId(row.id); }}>办理</Button> },
      ]} />
    {selectedId !== undefined && <Modal open width={720}
      title={`入职办理 · ${selected?.recruitment_number || selectedId}`}
      onCancel={() => {
        if (pendingId !== undefined) return;
        setRegistrationOpen(false);
        setSelectedId(undefined);
        if (initialId !== undefined) onCloseInitial?.();
      }} footer={null}>
      {error && <Alert type="error" title={error} />}
      {!selected && <Typography.Text>{state.loading ? "正在读取办理记录…" : "当前记录不可用"}</Typography.Text>}
      {selected && <Space orientation="vertical" size="large" style={{ width: "100%" }}>
        <Alert showIcon type={processingStatus(selected) === "已完成" ? "success" : "info"}
          title={processingStatus(selected)} description={<Space orientation="vertical">
            {nextStep(selected)}
            {selected.can_simulate && !selected.account.abandoned_at && !selected.registration_completed &&
              <Space wrap>
                {!selected.hiring_confirmed && <Button disabled={disabled}
                  onClick={() => void simulate(selected, "confirm_hiring")}>确认入职意愿</Button>}
                {selected.account.status !== "activated" && <Button disabled={disabled}
                  onClick={() => void simulate(selected)}>{selected.account.status === "pending" ? "模拟开通" : "模拟激活"}</Button>}
                {!selected.recruitment_link_verified && <Button disabled={disabled}
                  onClick={() => void simulate(selected, "verify_materials")}>核对招聘编号关联</Button>}
              </Space>}
          </Space>} />
        <Descriptions size="small" column={2} items={[
          { key: "id", label: "清单编号", children: selected.id },
          { key: "employee", label: "员工编号", children: selected.employee_no || "—" },
          { key: "training", label: "培训通过日期", children: selected.training_passed_date || "—" },
          { key: "intent", label: "入职意愿", children: selected.hiring_confirmed ? "已确认入职" : "待确认" },
        ]} />
        <details>
          <summary>飞书账号 · {labels[selected.account.status]}</summary>
          <Descriptions title="飞书账号" size="small" column={2} items={[
            { key: "status", label: "账号状态", children: labels[selected.account.status] },
            { key: "check", label: "激活核对", children: selected.account.activation_check ? checks[selected.account.activation_check] : "待核对" },
            { key: "created", label: "创建时间", children: time(selected.account.created_at) },
            { key: "activated", label: "激活时间", children: time(selected.account.activated_at) },
            ...(selected.account.abandoned_at ? [{ key: "abandoned", label: "放弃判定时间", children: time(selected.account.abandoned_at) }] : []),
          ]} />
          {selected.can_simulate && <Space wrap>
            {selected.account.status === "created" && selected.account.activation_check !== "abandoned" &&
              <Button disabled={disabled} onClick={() => void simulate(selected, "check_timeout")}>核对激活超时</Button>}
          </Space>}
        </details>
        <section>
          <Typography.Title level={5}>建档条件</Typography.Title>
          <Space orientation="vertical">
            <Space wrap>
              <Typography.Text type="secondary">招聘编号关联</Typography.Text>
              <Tag color={selected.recruitment_link_verified ? "green" : "orange"}>
                {selected.recruitment_link_verified ? "已核对" : "待核对"}
              </Tag>
            </Space>
            {blockerGroups.map(({ label, codes }) => {
              const pending = selected.registration_blockers.filter(code => codes.includes(code));
              return pending.length > 0 && <Space key={label} wrap>
                <Typography.Text type="secondary">{label}</Typography.Text>
                {pending.map(code => <Tag key={code}>{blockerLabels[code] ?? code}</Tag>)}
              </Space>;
            })}
            {selected.registration_blockers.filter(code => !blockerGroups.some(group => group.codes.includes(code)))
              .map(code => <Tag key={code}>{code}</Tag>)}
            {selected.can_simulate && !selected.account.abandoned_at && <Space wrap>
              {!selected.registration_completed && selected.hiring_confirmed &&
                selected.account.status === "activated" && selected.recruitment_link_verified &&
                <Button type="primary" disabled={disabled} onClick={() => { setError(""); setRegistrationOpen(true); }}>填写测试资料并建档</Button>}
            </Space>}
            {registrationOpen && !selected.registration_completed && <Form<LocalRegistrationInput>
              layout="vertical" onFinish={values => void register(selected, values)} disabled={disabled}>
              <Form.Item name="employee_no" label="测试员工编号" rules={[{ required: true, pattern: /^MCE[0-9]+$/, message: "请输入 MCE 开头的测试员工编号" }]}>
                <Input maxLength={64} />
              </Form.Item>
              <Form.Item name="name" label="测试姓名" rules={[{ required: true, whitespace: true, message: "请输入测试姓名" }]}>
                <Input maxLength={128} />
              </Form.Item>
              {([
                ["department_id", "部门 ID"], ["position_id", "岗位 ID"],
                ["work_location_id", "工作地点 ID"], ["manager_id", "直属经理人员 ID"],
              ] as const).map(([field, label]) => <Form.Item key={field} name={field} label={label}
                rules={[{ required: true, type: "integer", min: 1, message: `请输入有效的${label}` }]}>
                <InputNumber min={1} precision={0} />
              </Form.Item>)}
              {([
                ["materials_confirmed", "确认测试资料完整"], ["identity_confirmed", "确认测试身份已核验"],
              ] as const).map(([field, label]) => <Form.Item key={field} name={field} valuePropName="checked"
                rules={[{ validator: (_, value) => value === true ? Promise.resolve() : Promise.reject(new Error(label)) }]}>
                <Checkbox>{label}</Checkbox>
              </Form.Item>)}
              <Space>
                <Button type="primary" htmlType="submit" loading={pendingId === selected.id}>写入本地主库</Button>
                <Button onClick={() => { setRegistrationOpen(false); setError(""); }}>取消</Button>
              </Space>
            </Form>}
          </Space>
        </section>
        <section>
          <Descriptions title="合同" size="small" column={2} items={[
            { key: "signing", label: "签署状态", children: contractLabels[selected.contract_status] },
            { key: "launch", label: "发起情况", children: selected.contract_launch.task_id ||
              (selected.contract_launch.status === "needs_review" ? "结果待核对" :
                selected.contract_status !== "unknown" ? "已有签署记录" : selected.contract_launch.missing.join("、") || "可以发起") },
          ]} />
          <Typography.Paragraph type="secondary">账号激活后可准备合同资料。签署结果用于更新入职状态，建档条件在上方核对。</Typography.Paragraph>
          {selected.can_simulate && !selected.account.abandoned_at && <Space wrap>
            {selected.contract_launch.status === "pending" && selected.contract_status === "unknown" && <>
              {selected.account.status === "activated" && selected.contract_launch.missing.includes("合同测试资料未准备") &&
                <Button disabled={disabled} onClick={() => void simulate(selected, "prepare")}>准备测试资料</Button>}
              {!selected.contract_launch.missing.length && <>
                <Button disabled={disabled} onClick={() => void simulate(selected, "launch")}>模拟发起签约</Button>
                <Button disabled={disabled} onClick={() => void simulate(selected, "timeout")}>模拟发起超时</Button>
              </>}
            </>}
            {selected.contract_status !== "signed" && (selected.contract_launch.status === "launched" || selected.contract_status === "unsigned") &&
              <Button disabled={disabled} onClick={() => void simulate(selected, selected.contract_status === "unsigned")}>
                {selected.contract_status === "unknown" ? "模拟签署中" : "模拟签署完成"}
              </Button>}
          </Space>}
        </section>
      </Space>}
    </Modal>}
  </EntityListPage>;
}
