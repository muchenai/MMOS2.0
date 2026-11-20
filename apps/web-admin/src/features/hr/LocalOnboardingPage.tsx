import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { RightOutlined } from "@ant-design/icons";
import { useState } from "react";
import { Alert, Button, Checkbox, Descriptions, Form, Input, Modal, Select, Space, Table, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ApiError } from "../projects/api";
import { hrApi, type LocalContractAction, type LocalOnboardingRow, type LocalRegistrationInput } from "./api";

import { materialCheckLabels } from "./materialMatchIssues";
import { OnboardingPreparationPanel } from "./OnboardingPreparationPanel";
import { OnboardingRegistrationOptions } from "./OnboardingRegistrationOptions";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import "./local-onboarding.css";

const labels = { pending: "待开通", created: "已创建、待激活", activated: "已激活" };
const contractLabels = { unknown: "待确认", unsigned: "签署中", signed: "已签署" };
const contractOptions = Object.entries(contractLabels).map(([value, label]) => ({ value, label }));
const accountRequests = { queued: "已受理", checking: "办理中", review: "待核对", unknown: "原创建结果待核对", bound: "已关联" };
const accountEvidence = { existing_binding: "本次入职的已核实绑定", directory_match: "企业通讯录工号核对", original_request: "查回原创建请求", create_receipt: "飞书创建成功回执" };
const activationStates = { waiting: "已核实未激活", activated: "已核实激活", review: "待核对" };
function accountLabel(row: LocalOnboardingRow) {
  if (row.account_request?.state === "unknown") return "创建结果待核对";
  if (row.account.activation_state === "review") return "激活待核对";
  if (row.account_request?.state === "review" && row.account.status === "pending") return "待核对";
  return labels[row.account.status];
}
const processingOptions = ["办理中", "待签合同", "已完成", "退出待审批", "已终止"];

function processingStatus(row: LocalOnboardingRow) {
  if (row.training_terminated_at || row.exit?.state === "terminated") return "已终止";
  if (row.exit?.state === "requires_approval") return "退出待审批";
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
  identity: "正式候选身份或归属待核对",
  recruitment_number: "招聘编号尚未通过唯一性核验",
  number_owner: "原员工编号的预留归属待核对",
  historical_name: "主库已有同名人员，请核对历史档案",
  material_binding: "本人资料与本次清单的关联待核对",
  material_identity: "本人资料与候选身份信息不一致",
  activation_unverified: "缺少本次企业账号的可信激活记录",
  account_identity: "激活的企业账号与本次办理身份不一致",
  account_directory: "企业通讯录与候选来源的对应关系待核对",
  existing_binding: "现有人员关联与原建档凭据不一致",
  training_terminated: "培训已终止",
  hiring_declined: "人事已登记不入职",
  save_failed: "上次建档保存失败，可从本清单重新建档",
  department: "部门待确认",
  position: "岗位待确认",
  work_location: "工作地点待确认",
  manager: "直属经理待确认",
};

function nextStep(row: LocalOnboardingRow) {
  if (row.training_terminated_at) return row.training_account_followup_required
    ? "培训结果已更正为淘汰，入职已终止。请跟进飞书账号退出。"
    : "培训结果已更正为淘汰，入职已终止。";
  if (row.exit?.state === "requires_approval") return "账号已激活，请跟进离职审批。审批生效前保留账号和补贴待核对状态。";
  if (row.exit?.state === "terminated") return row.exit.account_cleanup === "pending"
    ? "入职已终止，请跟进账号清理。"
    : "入职已终止。";
  if (row.account.abandoned_at || row.account.activation_check === "abandoned") return "请核对放弃入职记录及后续退出处理。";
  if (row.registration_completed) {
    if (row.contract_status === "signed") return "入职办理已完成，可到人员主库查看档案。";
    if (row.contract_launch.status === "needs_review") return "人员已建档，合同发起结果待核对。请先确认签署任务是否已生成。";
    if (row.contract_launch.status === "retry_ready") return "已核实原请求未创建任务，等待后台重新发起。";
    return "人员已建档，请在下方合同区跟进签署。";
  }
  if (row.hiring_intent === "DECLINED") return "已记录不入职意愿，请跟进入职退出办理。";
  if (!row.hiring_confirmed) return "请先确认入职意愿。";
  if (row.account_request?.state === "unknown") return "请展开飞书账号，核对原创建请求。";
  if (row.account_request?.state === "checking" || row.account_request?.state === "queued") return "企业账号正在办理，可刷新查看结果。";
  if (row.account_request?.state === "review") return row.account_request.reason || "请核对企业账号办理依据。";
  if (row.account.activation_state === "review") return "企业账号已关联，激活状态待核对。";
  if (row.account.status === "pending") return "请开通企业飞书账号。";
  if (row.account.status === "created") return "请确认企业飞书账号已激活。";
  if (!row.recruitment_link_verified) return "请核对招聘编号关联。";
  if (row.formal_registration?.state === "failed") return "上次建档保存失败，请核对下方条件后重新建档。";
  if (row.formal_registration?.state === "ready") return "建档条件已齐全，可刷新查看自动办理结果。";
  if (row.formal_registration) return "请核对下方待办项。条件补齐后，系统会按原员工编号建档。";
  return "请在下方核对本人资料和任职信息，再添加进人员主库。";
}
const contractMaterialsMissing = "合同资料未准备";

function contractGuidance(row: LocalOnboardingRow) {
  if (row.training_terminated_at || row.exit) return "本次入职已停止继续签约。";
  if (row.account.abandoned_at) return "本次入职已判定放弃，请按退出流程处理。";
  if (row.contract_status === "signed") {
    return row.registration_completed
      ? "签署结果已记录。"
      : "签署结果已记录，可继续核对上方建档条件。";
  }
  if (row.contract_launch.status === "needs_review") {
    return "发起结果待核对，请先确认任务是否已生成。";
  }
  if (row.contract_launch.status === "retry_ready") return "已安排续办。后台将重新核验发起条件。";
  if (row.contract_status === "unsigned" || row.contract_launch.status === "launched") {
    return "等待签署结果。";
  }
  if (row.contract_launch.missing.length) {
    return `发起前待处理：${row.contract_launch.missing.join("、")}。`;
  }
  return "合同资料已就绪，可以发起签约。";
}

const formatTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "short", timeStyle: "medium", timeZone: "Asia/Shanghai",
});
const blockerGroups = [
  { label: "本人资料与身份", codes: ["personal_data", "identity"] },
  { label: "任职信息（人事维护）", codes: ["department", "position", "work_location", "manager"] },
  { label: "其他待核对项", codes: ["abandoned", "exited", "training", "hiring_intent", "account_activation"] },
];
const materialCodes = new Set(blockerGroups.slice(0, 2).flatMap(group => group.codes));
const materialStatuses = [...Object.values(materialCheckLabels), "有待核验项"];

function materialsStatus(row: LocalOnboardingRow) {
  if (row.material_check) return materialCheckLabels[row.material_check.state];
  if (!row.recruitment_link_verified) return "关联待核对";
  return row.registration_blockers.some(code => materialCodes.has(code)) ? "有待核验项" : "齐全";
}

function RecruitmentLinkReview({ row, candidateUrl, busy, onConfirm, onCancel }: {
  row: LocalOnboardingRow;
  candidateUrl: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const candidates = useResource(hrApi.localTrainingCandidates, { refreshOnPermissionsChanged: true });
  const matches = row.recruitment_number
    ? candidates.data?.filter(candidate => candidate.recruitment_number === row.recruitment_number) ?? []
    : [];
  const singleMatch = matches.length === 1 ? matches[0] : undefined;
  const match = singleMatch && (row.candidate_id == null || singleMatch.id === row.candidate_id)
    ? singleMatch : undefined;
  const feedback = candidates.loading ? "正在读取候选人记录…"
    : candidates.error ? "暂时无法读取候选人记录。"
    : matches.length > 1 ? "候选人库存在重复编号，请先核对来源。"
    : singleMatch && !match ? "同编号记录与本次入职关联的候选人不一致。"
    : !match ? "候选人库未找到同编号记录。"
    : match.number_verified ? "候选人库已核验该编号。请确认是同一位候选人。"
    : "请先在候选人库核验招聘编号。";
  return <section className="onboarding-dialog__panel" aria-label="招聘编号核对">
    <h3 className="onboarding-dialog__heading">招聘编号核对</h3>
    <Descriptions size="small" column={1} items={[
      { key: "onboarding", label: "入职清单招聘编号", children: row.recruitment_number || "未填写" },
      { key: "candidate", label: "候选人库招聘编号", children: match?.recruitment_number || "—" },
      ...(match ? [{ key: "id", label: "候选人记录编号", children: match.id }] : []),
    ]} />
    <Typography.Text type="secondary">{feedback}</Typography.Text>
    <Space wrap>
      <Button href={candidateUrl}>查看候选人记录</Button>
      <Button disabled={busy} onClick={onCancel}>取消</Button>
      <Button type="primary" disabled={busy || candidates.loading || !match?.number_verified}
        onClick={onConfirm}>确认关联</Button>
    </Space>
  </section>;
}

export function LocalOnboardingPage({ initialId, onCloseInitial }: { initialId?: number; onCloseInitial?: () => void }) {
  const state = useResource(hrApi.localOnboardingAccounts, {
    preserveDataOnReload: true,
    preserveDataOnError: true,
    refreshOnPermissionsChanged: true,
  });
  const [query, setQuery] = useState("");
  const [contractFilter, setContractFilter] = useState<LocalOnboardingRow["contract_status"]>();
  const [projectFilter, setProjectFilter] = useState<string>();
  const [processingFilter, setProcessingFilter] = useState<string>();
  const [materialsFilter, setMaterialsFilter] = useState<string>();
  const [selectedId, setSelectedId] = useState(initialId);
  const selected = state.data?.find(row => row.id === selectedId);
  const candidateQuery = selected && new URLSearchParams({
    recruitment_number: selected.recruitment_number ?? "",
    onboarding_id: String(selected.id),
  });
  const [pendingId, setPendingId] = useState<number>();
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const [preparationOpen, setPreparationOpen] = useState(false);
  const [exitReason, setExitReason] = useState<string>();
  const [intakeOpen, setIntakeOpen] = useState(false);
  const [recruitmentReviewOpen, setRecruitmentReviewOpen] = useState(false);
  const [error, setError] = useState("");
  const canManage = selected?.can_manage ?? selected?.can_simulate;
  const canAdvance = Boolean(selected && canManage && !selected.account.abandoned_at &&
    selected.account.activation_check !== "abandoned" && !selected.registration_completed &&
    !selected.training_terminated_at &&
    selected.hiring_intent !== "DECLINED");
  const accountIsNext = Boolean(selected?.hiring_confirmed && selected.account.status !== "activated");
  const numberIsNext = Boolean(selected?.hiring_confirmed && selected.account.status === "activated" && !selected.recruitment_link_verified);
  const candidateUrl = `/hr/candidates?${candidateQuery}`;

  function openRecruitmentReview() {
    setError("");
    setRecruitmentReviewOpen(true);
  }

  const [accountNotice, setAccountNotice] = useState<{ id: number; text: string; prior?: string; checked?: string | null }>();
  async function requestAccount(row: LocalOnboardingRow) {
    if (pendingId !== undefined) return;
    setPendingId(row.id);
    setError("");
    setAccountNotice(undefined);
    try {
      const receipt = await hrApi.requestCompanyAccount(row.id);
      setAccountNotice({ id: row.id, prior: row.account_request?.state, checked: row.account.activation_verified_at, text: receipt.reason || (receipt.state === "bound"
        ? "已受理激活核对，请刷新查看最新结果。" : "已受理，请刷新查看办理结果。") });
      state.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "账号办理请求失败，请重试。");
    } finally {
      setPendingId(undefined);
    }
  }
  async function requestExit(row: LocalOnboardingRow) {
    if (pendingId !== undefined || !exitReason?.trim()) return;
    setPendingId(row.id);
    setError("");
    try {
      await hrApi.requestLocalOnboardingExit(row.id, exitReason.trim());
      setExitReason(undefined);
      state.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "退出申请保存失败，请重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  async function retryRegistration(row: LocalOnboardingRow) {
    if (pendingId !== undefined || !row.formal_registration?.can_retry) return;
    setPendingId(row.id);
    setError("");
    try {
      const outcome = await hrApi.retryFormalRegistration(row.id, row.formal_registration.version);
      if (outcome.state !== "registered") {
        setError(outcome.blockers.map(code => blockerLabels[code] ?? code).join("、"));
      }
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "未取得建档结果，请刷新原清单后核对。");
    } finally {
      state.reload();
      setPendingId(undefined);
    }
  }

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
        if (action === "verify_materials") setRecruitmentReviewOpen(false);
      } else if (typeof action === "boolean") {
        await hrApi.simulateLocalContractReceipt(row.id, action);
      } else {
        await hrApi.simulateLocalContractLaunch(row.id, action);
      }
      state.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "操作失败，请刷新清单后重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  const disabled = state.loading || pendingId !== undefined;
  const checks = { continue: "可继续办理", review: "账号信息待核对", abandoned: "已判定放弃入职" };
  const time = (value?: string | null) => value ? formatTime.format(new Date(value)) : "—";
  const registrationStatus = (row: LocalOnboardingRow) => row.training_terminated_at ? "已终止" : row.account.abandoned_at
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
      ((row.material_check || row.recruitment_link_verified) && row.registration_blockers.includes(materialsFilter))));
  const hasFilters = Boolean(search || contractFilter || projectFilter || processingFilter || materialsFilter);

  return <EntityListPage title="入职清单" filters={<FilterPanel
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
    {state.data && !state.error && <Typography.Text type="secondary">共 {visibleRows.length} 条</Typography.Text>}
  </FilterPanel>}>
    {state.error && <Alert type="error" title="无法读取入职清单" />}
    <Table<LocalOnboardingRow> sticky scroll={{ x: 1080 }} rowKey="id" loading={state.loading && selectedId === undefined} size="middle"
      dataSource={visibleRows} locale={{ emptyText: hasFilters ? "没有符合条件的入职记录" : "暂无入职记录" }} columns={[
        { title: "姓名", dataIndex: "person_name", render: value => value || "—" },
        { title: "招聘编号", dataIndex: "recruitment_number", render: value => value || "—" },
        { title: "需求项目", dataIndex: "project", render: value => value || "—" },
        { title: "培训通过日期", dataIndex: "training_passed_date", render: value => value || "—" },
        { title: "办理状态", render: (_, row) => <Tag>{processingStatus(row)}</Tag> },
        { title: "飞书账号", render: (_, row) => <Tag color={row.account.status === "activated" ? "green" : undefined}>{accountLabel(row)}</Tag> },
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
        setPreparationOpen(false);
        setExitReason(undefined);
        setIntakeOpen(false);
        setRecruitmentReviewOpen(false);
        setSelectedId(undefined);
        if (initialId !== undefined) onCloseInitial?.();
      }} footer={null}>
      {error && <Alert type="error" title={error} />}
      {!selected && <Typography.Text>{state.loading ? "正在读取办理记录…" : "当前记录不可用"}</Typography.Text>}
      {selected && <div className="onboarding-dialog">
        <Alert className="onboarding-dialog__next" showIcon
          type={selected.account.abandoned_at || selected.training_terminated_at ? "warning" : processingStatus(selected) === "已完成" ? "success" : "info"}
          title={processingStatus(selected)} description={<div className="onboarding-dialog__next-content">
            {nextStep(selected)}
            {canAdvance && !selected.hiring_confirmed && selected.hiring_intent == null &&
              <div><Button type="primary" disabled={disabled}
                onClick={() => void simulate(selected, "confirm_hiring")}>确认入职意愿</Button></div>}
            {selected.can_simulate && canAdvance && accountIsNext &&
              <div><Button type="primary" disabled={disabled} onClick={() => void simulate(selected)}>
                {selected.account.status === "pending" ? "模拟开通" : "模拟激活"}
              </Button></div>}
            {canAdvance && numberIsNext && !recruitmentReviewOpen &&
              <div><Button type="primary" disabled={disabled}
                onClick={openRecruitmentReview}>核对招聘编号关联</Button></div>}
          </div>} />
        {recruitmentReviewOpen && canManage && !selected.account.abandoned_at &&
          !selected.registration_completed && !selected.recruitment_link_verified &&
          <RecruitmentLinkReview row={selected} candidateUrl={candidateUrl}
            busy={disabled} onCancel={() => { setRecruitmentReviewOpen(false); setError(""); }}
            onConfirm={() => void simulate(selected, "verify_materials")} />}
        <Descriptions className="onboarding-dialog__summary" size="small"
          column={{ xs: 1, sm: 2 }} items={[
          { key: "id", label: "清单编号", children: selected.id },
          { key: "employee", label: "员工编号", children: selected.employee_no || "—" },
          { key: "training", label: "培训通过日期", children: selected.training_passed_date || "—" },
          { key: "intent", label: "入职意愿", children: selected.hiring_intent === "DECLINED"
            ? "已记录不入职" : selected.hiring_confirmed ? "已确认入职" : "待确认" },
        ]} />
        {selected.can_prepare && (preparationOpen
          ? <OnboardingPreparationPanel key={selected.id} onboardingId={selected.id} busy={disabled} onSaved={state.reload} />
          : <Button onClick={() => setPreparationOpen(true)}>维护入职意愿和任职信息</Button>)}
        <details className="onboarding-account">
          <summary className="onboarding-account__toggle">
            <span className="onboarding-account__heading">
              <strong>飞书账号</strong>
              <Tag color={selected.account.status === "activated" ? "green" : undefined}>
                {accountLabel(selected)}
              </Tag>
            </span>
            <span className="onboarding-account__action">
              <span className="onboarding-account__expand">展开详情</span>
              <span className="onboarding-account__collapse">收起详情</span>
              <RightOutlined className="onboarding-account__chevron" aria-hidden="true" />
            </span>
          </summary>
          <div className="onboarding-account__body">
            <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
              { key: "status", label: "账号状态", children: accountLabel(selected) },
              { key: "check", label: "激活核对", children: selected.account.activation_check ? checks[selected.account.activation_check] : "待核对" },
              ...(selected.account_request ? [{ key: "request", label: "账号办理", children: accountRequests[selected.account_request.state] }] : []),
              ...(selected.account.evidence_source ? [{ key: "source", label: "账号依据", children: accountEvidence[selected.account.evidence_source] }] : []),
              ...(selected.account.activation_state ? [{ key: "activation", label: "飞书核验结果", children: activationStates[selected.account.activation_state] }] : []),
              { key: "created", label: "创建时间", children: selected.account.evidence_source && !selected.account.created_at
                ? "待核实原创建时间" : time(selected.account.created_at) },
              { key: "activated", label: "激活时间", children: time(selected.account.activated_at) },
              ...(selected.account.activation_verified_at ? [{
                key: "verified", label: "最近核验时间", children: time(selected.account.activation_verified_at),
              }] : []),
              ...(selected.account.last_confirmed_activation_state && selected.account.last_confirmed_activation_at ? [{
                key: "last-confirmed", label: "上次能确认的结果",
                children: `${activationStates[selected.account.last_confirmed_activation_state]}（${time(selected.account.last_confirmed_activation_at)}）`,
              }] : []),
              ...(selected.account.abandoned_at ? [{ key: "abandoned", label: "放弃判定时间", children: time(selected.account.abandoned_at) }] : []),
            ]} />
            <Space wrap>
              {selected.account_request?.reason && <Typography.Text type="warning">{selected.account_request.reason}</Typography.Text>}
              {accountNotice?.id === selected.id && accountNotice.prior === selected.account_request?.state &&
                accountNotice.checked === selected.account.activation_verified_at && <span role="status">{accountNotice.text}</span>}
              {selected.can_request_account && <Button disabled={disabled || selected.account_request?.state === "checking" || selected.account_request?.state === "queued"}
                onClick={() => void requestAccount(selected)}>
                {selected.account_request?.state === "unknown" ? "核对原创建请求" : selected.account.evidence_source ? "重新核对激活" : "办理企业账号"}
              </Button>}
              {(selected.account_request || accountNotice?.id === selected.id) && <Button disabled={disabled} onClick={() => state.reload()}>刷新账号结果</Button>}
              {selected.can_simulate && canAdvance && !accountIsNext && selected.account.status !== "activated" &&
                <Button disabled={disabled} onClick={() => void simulate(selected)}>
                  {selected.account.status === "pending" ? "模拟开通" : "模拟激活"}
                </Button>}
              {selected.can_simulate && selected.account.status === "created" && selected.account.activation_check !== "abandoned" &&
                <Button disabled={disabled} onClick={() => void simulate(selected, "check_timeout")}>核对激活超时</Button>}
            </Space>
          </div>
        </details>
        <section className="onboarding-dialog__panel" aria-label="建档条件">
          <h3 className="onboarding-dialog__heading">建档条件</h3>
          <div className="onboarding-dialog__checks">
            <div className="onboarding-dialog__check">
              <Typography.Text type="secondary">招聘编号关联</Typography.Text>
              <Space size={[6, 4]} wrap>
                <Tag color={selected.recruitment_link_verified ? "green" : "orange"}>
                  {selected.recruitment_link_verified ? "已核对" : "待核对"}
                </Tag>
                {canAdvance && !selected.recruitment_link_verified && !recruitmentReviewOpen && <>
                  {!numberIsNext && <Button type="link" size="small" disabled={disabled}
                    onClick={openRecruitmentReview}>核对招聘编号关联</Button>}
                  <Button type="link" size="small" disabled={disabled} href={candidateUrl}>去候选人库</Button>
                </>}
              </Space>
            </div>
            {blockerGroups.map(({ label, codes }) => {
              const pending = selected.registration_blockers.filter(code => codes.includes(code) &&
                (code !== "personal_data" || !selected.material_check || selected.material_check.state === "SUBMITTED"));
              return pending.length > 0 && <div className="onboarding-dialog__check" key={label}>
                <Typography.Text type="secondary">{label}</Typography.Text>
                <Space size={[6, 4]} wrap>
                  {pending.map(code => <Tag key={code}>{blockerLabels[code] ?? code}</Tag>)}
                </Space>
              </div>;
            })}
            {selected.registration_blockers.filter(code => !blockerGroups.some(group => group.codes.includes(code)))
              .map(code => <Tag key={code}>{blockerLabels[code] ?? code}</Tag>)}
            {selected.formal_registration?.can_retry && <Button type="primary" disabled={disabled}
              onClick={() => void retryRegistration(selected)}>重新建档</Button>}
            {selected.formal_registration?.person_id && <Button
              href={`/people/${selected.formal_registration.person_id}`}>查看人员档案</Button>}
            {selected.can_simulate && !selected.account.abandoned_at &&
              !selected.registration_completed && selected.hiring_confirmed &&
              selected.account.status === "activated" && selected.recruitment_link_verified &&
              <div><Button type="primary" disabled={disabled}
                onClick={() => { setError(""); setRegistrationOpen(true); }}>补充入职资料</Button></div>}
            {registrationOpen && !selected.registration_completed && <Form<LocalRegistrationInput>
              layout="vertical" onFinish={values => void register(selected, values)} disabled={disabled}>
              <Form.Item name="employee_no" label="员工编号" rules={[{ required: true, pattern: /^MCE[0-9]+$/, message: "请输入 MCE 开头的员工编号" }]}>
                <Input maxLength={64} />
              </Form.Item>
              <Form.Item name="name" label="姓名" rules={[{ required: true, whitespace: true, message: "请输入姓名" }]}>
                <Input maxLength={128} />
              </Form.Item>
              <OnboardingRegistrationOptions onboardingId={selected.id} busy={disabled} />
              {([
                ["materials_confirmed", "确认入职资料完整"], ["identity_confirmed", "确认身份已核验"],
              ] as const).map(([field, label]) => <Form.Item key={field} name={field} valuePropName="checked"
                rules={[{ validator: (_, value) => value === true ? Promise.resolve() : Promise.reject(new Error(label)) }]}>
                <Checkbox>{label}</Checkbox>
              </Form.Item>)}
              <Space>
                <Button type="primary" htmlType="submit" loading={pendingId === selected.id}>添加进人员主库</Button>
                <Button onClick={() => { setRegistrationOpen(false); setError(""); }}>取消</Button>
              </Space>
            </Form>}
          </div>
        </section>
        {selected.training_account_exit && <Alert type="warning" showIcon
          title={"账号退出待办 #" + selected.training_account_exit.id}
          description={{
            verify_account: "原开通请求已发出，待核对真实结果。",
            verify_activation: "账号已有依据，待核实激活情况后继续。",
            pending_cleanup: "已确认未激活，待人事跟进清理。",
            awaiting_approval: "账号已激活，待飞书离职审批及实际移除。",
          }[selected.training_account_exit.state]} />}
        {selected.training_subsidy && <TrainingSubsidySummary subsidy={selected.training_subsidy}
          candidateId={selected.candidate_id} reload={state.reload} busy={disabled} />}
        {selected.material_check ? <section className="onboarding-dialog__panel" aria-label="本人资料">
          <h3 className="onboarding-dialog__heading">本人资料</h3>
          <Space wrap>
            <Tag color={selected.material_check.state === "COMPLETE" ? "green" : undefined}>{materialsStatus(selected)}</Tag>
            {selected.material_intake_id && <Button onClick={() => setIntakeOpen(true)}>查看入职资料</Button>}
          </Space>
          {Boolean(selected.material_check.missing_fields?.length) && <Typography.Text>
            本人须补齐 {selected.material_check.missing_fields?.join("、")}
          </Typography.Text>}
        </section> : selected.material_submitted && <Alert type="info" title="员工已提交入职资料，待人事核验"
          action={selected.material_intake_id && <Button onClick={() => setIntakeOpen(true)}>查看入职资料</Button>} />}
        <section className="onboarding-dialog__panel" aria-label="合同">
          <h3 className="onboarding-dialog__heading">合同</h3>
          <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
            { key: "signing", label: "签署状态", children:
              <Tag color={selected.contract_status === "signed" ? "green" :
                selected.contract_status === "unsigned" ? "blue" : undefined}>
                {contractLabels[selected.contract_status]}
              </Tag> },
            ...(selected.signing_table_lookup_missing != null ? [{
              key: "signing-source", label: "签署依据", children: selected.signing_table_lookup_missing
                ? "沐晨签署表的招聘编号缺失，已按原员工编号和本次签署任务核对。"
                : "沐晨签署表的本次任务状态",
            }] : []),
            { key: "launch", label: "发起状态", children:
              selected.contract_launch.status === "needs_review" ? "待核对" :
                selected.contract_launch.status === "retry_ready" ? "待重新发起" :
                selected.contract_launch.status === "launched" ? "已发起" :
                  selected.contract_status !== "unknown" ? "已有签署记录" :
                  selected.contract_launch.missing.length ? "待准备" : "可以发起" },
            ...(selected.contract_launch.task_id ? [
              { key: "task", label: "签署任务编号", children: selected.contract_launch.task_id },
            ] : []),
          ]} />
          {selected.contract_launch.status === "needs_review"
            ? <Alert showIcon type="warning" title={contractGuidance(selected)} />
            : <Typography.Text type="secondary">{contractGuidance(selected)}</Typography.Text>}
          {selected.can_simulate && !selected.account.abandoned_at && <Space wrap>
            {selected.contract_launch.status === "pending" && selected.contract_status === "unknown" && <>
              {selected.account.status === "activated" && selected.contract_launch.missing.includes(contractMaterialsMissing) &&
                <Button disabled={disabled} onClick={() => void simulate(selected, "prepare")}>准备合同资料</Button>}
              {!selected.contract_launch.missing.length && <>
                <Button disabled={disabled} onClick={() => void simulate(selected, "launch")}>模拟发起签约</Button>
                <Button type="text" disabled={disabled} onClick={() => void simulate(selected, "timeout")}>模拟发起超时</Button>
              </>}
            </>}
            {selected.contract_status !== "signed" && (selected.contract_launch.status === "launched" || selected.contract_status === "unsigned") &&
              <Button disabled={disabled || (selected.contract_status === "unsigned" && selected.can_confirm_signature === false)}
                onClick={() => void simulate(selected, selected.contract_status === "unsigned")}>
                {selected.contract_status === "unknown" ? "模拟签署中" : "模拟签署完成"}
              </Button>}
          </Space>}
        </section>
        {selected.can_request_exit && <Button danger disabled={disabled}
          onClick={() => { setError(""); setExitReason(""); }}>
          {selected.hiring_intent == null ? "确认不入职" : "办理退出"}
        </Button>}
      </div>}
    </Modal>}
    {intakeOpen && selected?.material_intake_id &&
      <SubmittedMaterialDialog intakeId={selected.material_intake_id} onSaved={state.reload} close={() => setIntakeOpen(false)} />}
    {exitReason !== undefined && selected?.can_request_exit && <Modal open
      title={selected.hiring_intent == null ? "确认不入职" : "确认退出办理"}
      okText="保存退出处理" confirmLoading={pendingId === selected.id}
      okButtonProps={{ disabled: !exitReason.trim(), danger: true }}
      onCancel={() => { if (pendingId === undefined) setExitReason(undefined); }}
      onOk={() => void requestExit(selected)}>
      <Alert type="warning" title="保存后，本次入职将停止继续办理。" />
      {error && <Alert type="error" title={error} />}
      <Input.TextArea aria-label="确认不入职的依据" value={exitReason} maxLength={200}
        onChange={event => setExitReason(event.target.value)} />
    </Modal>}
  </EntityListPage>;
}
