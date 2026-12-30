import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { RightOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Descriptions, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, Typography } from "antd";
import { EntityListPage, FilterPanel } from "@mmos/ui";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useReturnOrigin, type ReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { useResource } from "../projects/useResource";
import { ApiError } from "../projects/api";
import { hrApi, type LocalContractAction, type LocalOnboardingRow, type LocalRegistrationInput } from "./api";

import { materialCheckLabels } from "./materialMatchIssues";
import { OnboardingPreparationPanel } from "./OnboardingPreparationPanel";
import { OnboardingRegistrationOptions } from "./OnboardingRegistrationOptions";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { ContractBatchDispatchModal, type BatchDispatchSeedPerson } from "../contracts/ContractBatchDispatchModal";
import { MAX_BATCH_PEOPLE } from "../contracts/contractDispatchApi";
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
const anomalyLabels = {
  INTENT_UNCONFIRMED: "入职意愿待确认",
  ACCOUNT_UNACTIVATED: "企业账号未激活",
  CONTRACT_UNSIGNED: "合同未签",
  MATERIAL_INCOMPLETE: "入职资料不全",
} as const;
const anomalyStateLabels = { OPEN: "待处理", NEEDS_REVIEW: "待核对", RESOLVED: "已解决" } as const;
const anomalyRoleLabels = { PROJECT_MANAGER: "项目经理", DEPARTMENT_MANAGER: "部门经理", HR: "人事" } as const;
const anomalyDispatchStateLabels = {
  QUEUED: "提醒待发送",
  SENT: "提醒已发送",
  FAILED: "提醒发送失败",
  BLOCKED: "接收人待配置",
  NOT_REQUIRED: "无需发送",
} as const;
const anomalyHandoffLabels: Record<string, string> = {
  project_ended: "项目已结束，转交人事",
  training_passed: "培训通过后自动生成",
};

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

type OnboardingStepAction = "confirm_hiring" | "request_account" | "simulate_account" | "recruitment_review";
type OnboardingStep = { message: string; action?: OnboardingStepAction; label?: string };

function canAdvanceRow(row: LocalOnboardingRow) {
  const canManage = row.can_manage ?? row.can_simulate;
  return canManage && !row.account.abandoned_at && row.account.activation_check !== "abandoned" &&
    !row.registration_completed && !row.training_terminated_at && row.hiring_intent !== "DECLINED";
}

function accountActionLabel(row: LocalOnboardingRow) {
  if (row.account_request?.state === "unknown") return "核对原创建请求";
  if (row.account.evidence_source) return "重新核对激活";
  return "办理企业飞书账号";
}

function currentStep(row: LocalOnboardingRow): OnboardingStep {
  if (row.training_terminated_at) return row.training_account_followup_required
    ? { message: "培训结果已更正为淘汰，入职已终止。请跟进飞书账号退出。" }
    : { message: "培训结果已更正为淘汰，入职已终止。" };
  if (row.exit?.state === "requires_approval") return { message: "账号已激活，请跟进离职审批。审批生效前保留账号和补贴待核对状态。" };
  if (row.exit?.state === "terminated") return { message: row.exit.account_cleanup === "pending"
    ? "入职已终止，请跟进账号清理。"
    : "入职已终止。" };
  if (row.account.abandoned_at || row.account.activation_check === "abandoned") return { message: "请核对放弃入职记录及后续退出处理。" };
  if (row.registration_completed) {
    if (row.contract_status === "signed") return { message: "入职办理已完成，可到人员主库查看档案。" };
    if (row.contract_launch.status === "needs_review") return { message: "人员已建档，合同发起结果待核对。请先确认签署任务是否已生成。" };
    if (row.contract_launch.status === "retry_ready") return { message: "已核实原请求未创建任务，等待后台重新发起。" };
    return { message: "人员已建档，请在下方合同区跟进签署。" };
  }
  if (row.hiring_intent === "DECLINED") return { message: "已记录不入职意愿，请跟进入职退出办理。" };
  if (!row.hiring_confirmed) return { message: "请先确认入职意愿。",
    action: canAdvanceRow(row) && row.hiring_intent == null ? "confirm_hiring" : undefined,
    label: canAdvanceRow(row) && row.hiring_intent == null ? "确认入职意愿" : undefined };
  if (row.account_request?.state === "unknown") return { message: "请展开飞书账号，核对原创建请求。",
    action: row.can_request_account ? "request_account" : undefined, label: row.can_request_account ? accountActionLabel(row) : undefined };
  if (row.account_request?.state === "checking" || row.account_request?.state === "queued") return { message: "企业账号正在办理，可刷新查看结果。" };
  if (row.account_request?.state === "review") return { message: row.account_request.reason || "请核对企业账号办理依据。",
    action: row.can_request_account ? "request_account" : undefined, label: row.can_request_account ? accountActionLabel(row) : undefined };
  if (row.account.activation_state === "review") return { message: "企业账号已关联，激活状态待核对。",
    action: row.can_request_account ? "request_account" : undefined, label: row.can_request_account ? accountActionLabel(row) : undefined };
  if (row.account.status === "pending") {
    return { message: "请开通企业飞书账号。",
      action: row.can_simulate && canAdvanceRow(row) ? "simulate_account" : row.can_request_account ? "request_account" : undefined,
      label: row.can_simulate && canAdvanceRow(row) ? "模拟开通" : row.can_request_account ? "办理企业飞书账号" : undefined };
  }
  if (row.account.status === "created") return { message: "请确认企业飞书账号已激活。",
    action: row.can_simulate && canAdvanceRow(row) ? "simulate_account" : undefined,
    label: row.can_simulate && canAdvanceRow(row) ? "模拟激活" : undefined };
  if (!row.recruitment_link_verified) return { message: "请核对招聘编号关联。",
    action: canAdvanceRow(row) ? "recruitment_review" : undefined, label: canAdvanceRow(row) ? "核对招聘编号关联" : undefined };
  if (row.formal_registration?.state === "failed") return { message: "上次建档保存失败，请核对下方条件后重新建档。" };
  if (row.formal_registration?.state === "ready") return { message: "建档条件已齐全，可刷新查看自动办理结果。" };
  if (row.formal_registration) return { message: "请核对下方待办项。条件补齐后，系统会按原员工编号建档。" };
  return { message: "请在下方核对本人资料和任职信息，再添加进人员主库。" };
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

type OnboardingAnomalyItem = NonNullable<LocalOnboardingRow["anomalies"]>[number];
type AnomalyGroup = {
  kind: OnboardingAnomalyItem["kind"];
  items: OnboardingAnomalyItem[];
  state: OnboardingAnomalyItem["state"];
  priority: boolean;
  latestDate: string;
  reasons: string[];
  handoffBases: string[];
};

function groupAnomaliesByKind(items: OnboardingAnomalyItem[]): AnomalyGroup[] {
  const map = new Map<OnboardingAnomalyItem["kind"], OnboardingAnomalyItem[]>();
  for (const item of items) {
    const bucket = map.get(item.kind) ?? [];
    bucket.push(item);
    map.set(item.kind, bucket);
  }
  const groups: AnomalyGroup[] = [];
  for (const [kind, list] of map.entries()) {
    const state: OnboardingAnomalyItem["state"] = list.some(i => i.state === "NEEDS_REVIEW")
      ? "NEEDS_REVIEW"
      : list.some(i => i.state === "OPEN")
        ? "OPEN"
        : "RESOLVED";
    const latestDate = list.reduce(
      (max, cur) => (cur.reminder_date && cur.reminder_date > max ? cur.reminder_date : max),
      list[0]?.reminder_date ?? "",
    );
    const reasons = Array.from(new Set(list.map(i => (i.reason ?? "").trim()).filter(Boolean)));
    const handoffBases = Array.from(new Set(list.map(i => (i.handoff_basis ?? "").trim()).filter(Boolean)));
    groups.push({
      kind,
      items: list,
      state,
      priority: list.some(i => i.priority),
      latestDate,
      reasons,
      handoffBases,
    });
  }
  return groups;
}

function formatRecipientDelivery(anomaly: OnboardingAnomalyItem): { text: string; tone?: string } {
  const roleLabel = anomalyRoleLabels[anomaly.recipient_role];
  const target = anomaly.recipient_name ? `${roleLabel}（${anomaly.recipient_name}）` : roleLabel;
  const dispatches = anomaly.dispatches ?? [];
  if (!dispatches.length) {
    return { text: target };
  }
  const latestDispatch = dispatches[dispatches.length - 1];
  const stateText = anomalyDispatchStateLabels[latestDispatch.state] ?? latestDispatch.state;
  const tone =
    latestDispatch.state === "BLOCKED" || latestDispatch.state === "FAILED"
      ? "orange"
      : latestDispatch.state === "SENT"
        ? "blue"
        : undefined;
  return { text: `${target} · ${stateText}`, tone };
}

function OnboardingAnomalySection({
  row,
  busyIds,
  disabled,
  canManage,
  onRecheck,
  onResolve,
}: {
  row: LocalOnboardingRow;
  busyIds: Set<number>;
  disabled: boolean;
  canManage: boolean;
  onRecheck: (ids: number[]) => void;
  onResolve: (ids: number[]) => void;
}) {
  const anomalies = row.anomalies ?? [];
  const [expanded, setExpanded] = useState(false);
  const [resolvedExpanded, setResolvedExpanded] = useState(false);
  const activeAnomalies = anomalies.filter(a => a.state !== "RESOLVED");
  const resolvedAnomalies = anomalies.filter(a => a.state === "RESOLVED");
  const activeGroups = groupAnomaliesByKind(activeAnomalies);
  const resolvedGroups = groupAnomaliesByKind(resolvedAnomalies);
  const shouldCollapseActive = activeGroups.length > 1 && !expanded;
  const latestActive = activeGroups[0];
  const visibleActiveGroups = shouldCollapseActive ? [] : activeGroups;

  const renderGroupCard = (group: AnomalyGroup) => {
    const groupIds = group.items.map(i => i.id);
    const openIds = group.items.filter(i => i.state !== "RESOLVED").map(i => i.id);
    const isBusy = groupIds.some(id => busyIds.has(id));
    return (
      <div key={`${group.kind}-${group.state}`} className="onboarding-anomaly-card">
        <div className="onboarding-anomaly-card__header">
          <Space wrap size={[6, 4]}>
            <Typography.Text strong>{anomalyLabels[group.kind]}</Typography.Text>
            <Tag color={group.state === "RESOLVED" ? "green" : group.state === "NEEDS_REVIEW" ? "orange" : "red"}>
              {anomalyStateLabels[group.state]}
            </Tag>
            {group.priority && <Tag color="volcano">重点提醒</Tag>}
            {group.latestDate && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                提醒日期：{group.latestDate}
              </Typography.Text>
            )}
          </Space>
          {canManage && (
            <Space size={4} className="onboarding-anomaly-card__actions">
              <Button size="small" loading={isBusy} disabled={disabled}
                onClick={() => onRecheck(openIds.length ? openIds : groupIds)}>重新核对</Button>
              {openIds.length > 0 && (
                <Popconfirm
                  title="确认已解决该入职异常？"
                  description="确认后将停止该项异常提醒，请确保对应问题已实际处理完成。"
                  okText="确认已解决"
                  cancelText="取消"
                  onConfirm={() => onResolve(openIds)}
                >
                  <Button size="small" type="link" loading={isBusy} disabled={disabled}>
                    确认已解决
                  </Button>
                </Popconfirm>
              )}
            </Space>
          )}
        </div>
        <div className="onboarding-anomaly-card__recipients">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>通知对象：</Typography.Text>
          {group.items.map(item => {
            const info = formatRecipientDelivery(item);
            return (
              <Tag key={item.id} color={info.tone} style={{ marginInlineEnd: 0 }}>
                {info.text}
              </Tag>
            );
          })}
        </div>
        {group.handoffBases.length > 0 && (
          <div className="onboarding-anomaly-card__meta">
            <span>
              触发来源：{group.handoffBases.map(b => anomalyHandoffLabels[b] ?? b).join("、")}
            </span>
          </div>
        )}
        {group.reasons.length > 0 && (
          <div className="onboarding-anomaly-card__reason">
            <Typography.Text type="warning">{group.reasons.join("；")}</Typography.Text>
          </div>
        )}
      </div>
    );
  };

  return <section className="onboarding-dialog__panel" aria-label="入职异常提醒">
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
      <Space wrap size={[6, 4]}>
        <h3 className="onboarding-dialog__heading">入职异常提醒</h3>
        {activeGroups.length > 0 && (
          <Tag color="orange">
            待处理 {activeGroups.length} 类{activeAnomalies.length > activeGroups.length ? `（${activeAnomalies.length} 条通知）` : ""}
          </Tag>
        )}
        {activeGroups.length === 0 && resolvedAnomalies.length > 0 && (
          <Tag color="green">已全部解决（{resolvedAnomalies.length} 条）</Tag>
        )}
      </Space>
      {activeGroups.length > 1 && (
        <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => setExpanded(prev => !prev)}>
          {expanded ? "收起异常提醒" : `展开全部 ${activeGroups.length} 类待处理`}
        </Button>
      )}
    </div>
    {!anomalies.length && <Typography.Text type="secondary">暂无异常提醒</Typography.Text>}
    {shouldCollapseActive && latestActive && (
      <div className="onboarding-anomaly-card">
        <div className="onboarding-anomaly-card__header">
          <Space wrap size={[6, 4]}>
            <Typography.Text strong>最新：{anomalyLabels[latestActive.kind]}</Typography.Text>
            <Tag color={latestActive.state === "NEEDS_REVIEW" ? "orange" : "red"}>
              {anomalyStateLabels[latestActive.state]}
            </Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              提醒日期：{latestActive.latestDate}
            </Typography.Text>
          </Space>
        </div>
        <div className="onboarding-anomaly-card__recipients">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>通知对象：</Typography.Text>
          {latestActive.items.map(item => {
            const info = formatRecipientDelivery(item);
            return (
              <Tag key={item.id} color={info.tone} style={{ marginInlineEnd: 0 }}>
                {info.text}
              </Tag>
            );
          })}
        </div>
        {latestActive.reasons.length > 0 && (
          <div className="onboarding-anomaly-card__reason">
            <Typography.Text type="warning">{latestActive.reasons.join("；")}</Typography.Text>
          </div>
        )}
      </div>
    )}
    {visibleActiveGroups.length > 0 && (
      <div className="onboarding-anomaly-list">
        {visibleActiveGroups.map(renderGroupCard)}
      </div>
    )}
    {resolvedAnomalies.length > 0 && (
      <div className="onboarding-anomaly-resolved">
        <Button
          type="link"
          size="small"
          style={{ paddingInline: 0 }}
          aria-expanded={resolvedExpanded}
          onClick={() => setResolvedExpanded(prev => !prev)}
        >
          {resolvedExpanded ? `收起已解决历史（${resolvedAnomalies.length} 条）` : `已解决历史（${resolvedAnomalies.length} 条）`}
        </Button>
        {resolvedExpanded && (
          <div className="onboarding-anomaly-list" style={{ marginTop: 6 }}>
            {resolvedGroups.map(renderGroupCard)}
          </div>
        )}
      </div>
    )}
  </section>;
}

const blockerGroups = [
  { label: "本人资料与身份", codes: ["personal_data", "identity"] },
  { label: "任职信息（人事维护）", codes: ["department", "position", "work_location", "manager"] },
  { label: "其他待核对项", codes: ["abandoned", "exited", "training", "hiring_intent", "account_activation"] },
];
const materialCodes = new Set(blockerGroups.slice(0, 2).flatMap(group => group.codes));
const materialStatuses = [...Object.values(materialCheckLabels), "有待核验项"];

type RegistrationCondition = { key: string; label: string; pending: boolean; detail?: string };
const accountBlockerCodes = new Set(["account_activation", "activation_unverified", "account_identity", "account_directory", "existing_binding"]);
const recruitmentBlockerCodes = new Set(["recruitment_number", "historical_name"]);
const employmentBlockerCodes = new Set(["department", "position", "work_location", "manager"]);
const materialBlockerCodes = new Set(["personal_data", "material_binding", "material_identity"]);

function registrationConditions(row: LocalOnboardingRow): RegistrationCondition[] {
  const blockers = new Set(row.registration_blockers);
  const accountIssues = [...accountBlockerCodes].filter(code => blockers.has(code) && code !== "account_activation");
  const recruitmentIssues = [...recruitmentBlockerCodes].filter(code => blockers.has(code));
  const employmentIssues = [...employmentBlockerCodes].filter(code => blockers.has(code));
  const accountPending = row.account.status !== "activated" || accountIssues.length > 0 || blockers.has("account_activation");
  const recruitmentPending = !row.recruitment_link_verified || recruitmentIssues.length > 0;
  const employmentPending = employmentIssues.length > 0;
  // 已提交入职资料且核验齐全时，身份/工号尚未分配归入“其他前置条件”，不误标“入职材料”为待处理。
  const materialIdentityPending = row.material_check == null && blockers.has("identity");
  const materialIssues = [
    ...(materialIdentityPending ? ["identity"] : []),
    ...[...materialBlockerCodes].filter(code => blockers.has(code)),
  ];
  const materialPending = (row.material_check != null && row.material_check.state !== "COMPLETE") ||
    materialIssues.length > 0;
  const contractPending = row.contract_status !== "signed";
  const knownCodes = new Set([
    ...accountBlockerCodes,
    ...recruitmentBlockerCodes,
    ...employmentBlockerCodes,
    ...materialBlockerCodes,
    ...(materialIdentityPending ? ["identity"] : []),
  ]);
  const other = row.registration_blockers.filter(code => !knownCodes.has(code));
  return [
    { key: "account", label: "企业飞书账号", pending: accountPending,
      detail: accountIssues.length ? accountIssues.map(code => blockerLabels[code] ?? code).join("、") : accountLabel(row) },
    { key: "recruitment", label: "招聘编号关联", pending: recruitmentPending,
      detail: recruitmentIssues.length ? recruitmentIssues.map(code => blockerLabels[code] ?? code).join("、") : row.recruitment_link_verified ? "已核对" : "待核对" },
    { key: "employment", label: "任职信息", pending: employmentPending,
      detail: employmentPending ? employmentIssues.map(code => blockerLabels[code] ?? code).join("、") : "已填写" },
    { key: "materials", label: "入职材料", pending: materialPending,
      detail: row.material_check?.missing_fields?.length
        ? `待补齐：${row.material_check.missing_fields.join("、")}`
        : materialIssues.length
          ? materialIssues.map(code => blockerLabels[code] ?? code).join("、")
          : materialsStatus(row) },
    { key: "contract", label: "合同", pending: contractPending, detail: contractLabels[row.contract_status] },
    ...(other.length ? [{ key: "other", label: "其他前置条件", pending: true,
      detail: other.map(code => blockerLabels[code] ?? code).join("、") }] : []),
  ];
}

function materialsStatus(row: LocalOnboardingRow) {
  if (row.material_check) return materialCheckLabels[row.material_check.state];
  if (!row.recruitment_link_verified) return "关联待核对";
  return row.registration_blockers.some(code => materialCodes.has(code)) ? "有待核验项" : "齐全";
}

function RecruitmentLinkReview({ row, candidateUrl, navigate, busy, onConfirm, onCancel }: {
  row: LocalOnboardingRow;
  candidateUrl: string;
  navigate?: (path: string) => void;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const candidates = useResource(
    useCallback(
      (signal: AbortSignal) =>
        row.recruitment_number
          ? hrApi.localTrainingCandidates(signal, row.recruitment_number)
          : Promise.resolve([]),
      [row.recruitment_number],
    ),
    { refreshOnPermissionsChanged: true },
  );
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
      <Button {...spaLinkProps(candidateUrl, navigate)}>查看候选人记录</Button>
      <Button disabled={busy} onClick={onCancel}>取消</Button>
      <Button type="primary" disabled={busy || candidates.loading || !match?.number_verified}
        onClick={onConfirm}>确认关联</Button>
    </Space>
  </section>;
}

type OnboardingFiltersState = {
  query: string;
  contractFilter?: LocalOnboardingRow["contract_status"];
  projectFilter?: string;
  processingFilter?: string;
  materialsFilter?: string;
  page: number;
};

const DEFAULT_ONBOARDING_FILTERS: OnboardingFiltersState = {
  query: "",
  contractFilter: undefined,
  projectFilter: undefined,
  processingFilter: undefined,
  materialsFilter: undefined,
  page: 1,
};

const VALID_CONTRACT_STATUSES = new Set<LocalOnboardingRow["contract_status"]>(["unknown", "unsigned", "signed"]);

function normalizeOnboardingFilters(raw: unknown, fallback: OnboardingFiltersState): OnboardingFiltersState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<OnboardingFiltersState>;
  return {
    query: typeof candidate.query === "string" ? candidate.query : "",
    contractFilter:
      typeof candidate.contractFilter === "string" && VALID_CONTRACT_STATUSES.has(candidate.contractFilter as LocalOnboardingRow["contract_status"])
        ? (candidate.contractFilter as LocalOnboardingRow["contract_status"])
        : undefined,
    projectFilter: typeof candidate.projectFilter === "string" && candidate.projectFilter ? candidate.projectFilter : undefined,
    processingFilter: typeof candidate.processingFilter === "string" && candidate.processingFilter ? candidate.processingFilter : undefined,
    materialsFilter: typeof candidate.materialsFilter === "string" && candidate.materialsFilter ? candidate.materialsFilter : undefined,
    page: typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
  };
}

function isExternalOnboardingOrigin(origin: ReturnOrigin | undefined): origin is ReturnOrigin {
  if (!origin) return false;
  return (
    /^\/hr\/candidates\/[1-9]\d*$/.test(origin.pathname) ||
    /^\/people\/[1-9]\d*$/.test(origin.pathname) ||
    origin.pathname === "/hr/contracts" ||
    /^\/todos(?:\/[1-9]\d*)?$/.test(origin.pathname) ||
    /^\/projects\/[1-9]\d*(?:\/.*)?$/.test(origin.pathname) ||
    origin.pathname === "/project-people"
  );
}

export function LocalOnboardingPage({
  initialId,
  onCloseInitial,
  navigate,
  canDispatchContracts = false,
}: {
  initialId?: number;
  onCloseInitial?: () => void;
  navigate?: (path: string) => void;
  canDispatchContracts?: boolean;
}) {
  const [filters, setFilters, resetFilters] = usePersistedState<OnboardingFiltersState>(
    "hr.onboarding",
    DEFAULT_ONBOARDING_FILTERS,
    { enabled: initialId === undefined, normalize: normalizeOnboardingFilters },
  );
  const { query, contractFilter, projectFilter, processingFilter, materialsFilter, page } = filters;
  const [cachedProjects, setCachedProjects] = useState<string[]>([]);
  const load = useCallback(
    (signal: AbortSignal) =>
      hrApi.localOnboardingAccountsPage(
        {
          page,
          page_size: 20,
          ...(query.trim() ? { q: query.trim() } : {}),
          ...(contractFilter ? { contract_status: contractFilter } : {}),
          ...(projectFilter ? { project: projectFilter } : {}),
          ...(processingFilter ? { processing_status: processingFilter } : {}),
          ...(materialsFilter ? { materials_status: materialsFilter } : {}),
        },
        signal,
      ).then(data => {
        const nextProjects = data.filter_options?.projects;
        if (nextProjects?.length) {
          setCachedProjects(prev => Array.from(new Set([...prev, ...nextProjects])));
        }
        return data;
      }),
    [page, query, contractFilter, projectFilter, processingFilter, materialsFilter],
  );
  const state = useResource(load, {
    preserveDataOnReload: true,
    preserveDataOnError: true,
    refreshOnPermissionsChanged: true,
  });
  const [prevInitialId, setPrevInitialId] = useState(initialId);
  const [selectedId, setSelectedId] = useState(initialId);
  const initialOrigin = useReturnOrigin(initialId !== undefined ? `onboarding:${initialId}` : null);
  const pageItems = state.data?.items ?? [];
  const selectedOnPage = pageItems.find(row => row.id === selectedId);
  const needsDetail = selectedId !== undefined && !selectedOnPage;
  const loadSelected = useCallback(
    (signal: AbortSignal) =>
      needsDetail
        ? hrApi.localOnboardingAccounts(signal, undefined, selectedId).then(rows => rows.find(row => row.id === selectedId))
        : Promise.resolve(undefined),
    [selectedId, needsDetail],
  );
  const fallbackSelected = useResource(loadSelected, {
    refreshOnPermissionsChanged: true,
    preserveDataOnReload: true,
    preserveDataOnError: true,
  });
  const selected = selectedOnPage ?? fallbackSelected.data;
  const refreshing = state.loading || (needsDetail && fallbackSelected.loading);
  const readFailed = !!state.error || (needsDetail && !fallbackSelected.loading && (!!fallbackSelected.error || !selected));
  const reloadList = () => {
    state.reload();
    if (needsDetail) fallbackSelected.reload();
  };
  const candidateQuery = selected && new URLSearchParams({
    recruitment_number: selected.recruitment_number ?? "",
    onboarding_id: String(selected.id),
  });
  const [pendingId, setPendingId] = useState<number>();
  const [anomalyPendingIds, setAnomalyPendingIds] = useState<Set<number>>(() => new Set());
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const [preparationOpen, setPreparationOpen] = useState(false);
  const [exitReason, setExitReason] = useState<string>();
  const [selectedBatchRows, setSelectedBatchRows] = useState<Record<number, BatchDispatchSeedPerson>>({});
  const [singleDispatchSeed, setSingleDispatchSeed] = useState<BatchDispatchSeedPerson | null>(null);
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const selectedBatchList = Object.values(selectedBatchRows);
  const [intakeOpen, setIntakeOpen] = useState(false);
  const [recruitmentReviewOpen, setRecruitmentReviewOpen] = useState(false);
  const [error, setError] = useState("");
  if (prevInitialId !== initialId) {
    setPrevInitialId(initialId);
    setSelectedId(initialId);
    setError("");
    setRegistrationOpen(false);
    setPreparationOpen(false);
    setExitReason(undefined);
    setIntakeOpen(false);
    setRecruitmentReviewOpen(false);
  }
  const canManage = selected?.can_manage ?? selected?.can_simulate;
  const canAdvance = Boolean(selected && canAdvanceRow(selected));
  const accountDetailsRef = useRef<HTMLDetailsElement>(null);
  const candidateUrl = `/hr/candidates?${candidateQuery}`;

  function openRecruitmentReview() {
    setError("");
    setRecruitmentReviewOpen(true);
  }

  function openAccountDetails() {
    if (accountDetailsRef.current) accountDetailsRef.current.open = true;
  }

  const { message } = App.useApp();
  const refreshNotice = useRef<{ text: string; selectedId?: number; load: typeof load } | undefined>(undefined);
  function refresh(text: string) {
    refreshNotice.current = { text, selectedId, load };
    reloadList();
  }
  useEffect(() => {
    const notice = refreshNotice.current;
    if (!notice || refreshing) return;
    refreshNotice.current = undefined;
    if (!readFailed && notice.selectedId === selectedId && notice.load === load) void message.success?.(notice.text);
  }, [refreshing, readFailed, selectedId, load, message]);
  const disabled = refreshing || readFailed || pendingId !== undefined || anomalyPendingIds.size > 0;
  const [accountNotice, setAccountNotice] = useState<{ id: number; text: string; prior?: string; checked?: string | null }>();
  async function requestAccount(row: LocalOnboardingRow) {
    if (disabled) return;
    setPendingId(row.id);
    setError("");
    setAccountNotice(undefined);
    try {
      const receipt = await hrApi.requestCompanyAccount(row.id);
      setAccountNotice({ id: row.id, prior: row.account_request?.state, checked: row.account.activation_verified_at, text: receipt.reason || (receipt.state === "bound"
        ? "已受理激活核对，请刷新查看最新结果。" : "已受理，请刷新查看办理结果。") });
      reloadList();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "账号办理请求失败，请重试。");
    } finally {
      setPendingId(undefined);
    }
  }
  async function requestExit(row: LocalOnboardingRow) {
    if (disabled || !exitReason?.trim()) return;
    setPendingId(row.id);
    setError("");
    try {
      await hrApi.requestLocalOnboardingExit(row.id, exitReason.trim());
      setExitReason(undefined);
      reloadList();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "退出申请保存失败，请重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  function openSingleContractDispatch(row: LocalOnboardingRow) {
    setSingleDispatchSeed({
      itemKey: `onboarding-${row.id}`,
      onboardingId: row.id,
      personId: row.formal_registration?.person_id ?? null,
      name: row.person_name || row.recruitment_number || `入职#${row.id}`,
      employeeNo: row.employee_no || "",
      scene: "ONBOARDING",
    });
    setBatchModalOpen(true);
  }

  async function processAnomalies(anomalyIds: number[], action: "recheck" | "resolve") {
    if (disabled || !anomalyIds.length) return;
    setAnomalyPendingIds(new Set(anomalyIds));
    setError("");
    let succeededCount = 0;
    try {
      for (const anomalyId of anomalyIds) {
        if (action === "resolve") await hrApi.resolveOnboardingAnomaly(anomalyId);
        else await hrApi.recheckOnboardingAnomaly(anomalyId);
        succeededCount += 1;
      }
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "异常提醒处理失败，请重试。");
    } finally {
      if (succeededCount > 0) reloadList();
      setAnomalyPendingIds(new Set());
    }
  }

  async function retryRegistration(row: LocalOnboardingRow) {
    if (disabled || !row.formal_registration?.can_retry) return;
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
      reloadList();
      setPendingId(undefined);
    }
  }

  async function register(row: LocalOnboardingRow, values: LocalRegistrationInput) {
    if (disabled) return;
    setPendingId(row.id);
    setError("");
    try {
      await hrApi.registerLocalOnboardingPerson(row.id, values);
      setRegistrationOpen(false);
      reloadList();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "建档失败，请核对资料后重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  async function simulate(row: LocalOnboardingRow, action?: boolean | LocalContractAction | "check_timeout" | "confirm_hiring" | "verify_materials") {
    if (disabled) return;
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
      reloadList();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "操作失败，请刷新清单后重试。");
    } finally {
      setPendingId(undefined);
    }
  }

  function executeCurrentStep(row: LocalOnboardingRow, action: OnboardingStepAction) {
    if (action === "confirm_hiring") return void simulate(row, action);
    if (action === "simulate_account") return void simulate(row);
    if (action === "request_account") {
      openAccountDetails();
      return void requestAccount(row);
    }
    openRecruitmentReview();
  }

  const checks = { continue: "可继续办理", review: "账号信息待核对", abandoned: "已判定放弃入职" };
  const time = (value?: string | null) => formatDateTime(value);
  const registrationStatus = (row: LocalOnboardingRow) => row.training_terminated_at ? "已终止" : row.account.abandoned_at
    ? "已判定放弃入职"
    : row.registration_blockers.length ? `${row.registration_blockers.length} 项待核对` : "条件齐全";
  const search = query.trim();
  const projects = cachedProjects.length ? cachedProjects : (state.data?.filter_options?.projects ?? []);
  const hasFilters = Boolean(search || contractFilter || projectFilter || processingFilter || materialsFilter);
  const handleClampPage = useCallback((nextPage: number) => {
    setFilters(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setFilters]);
  useClampPage(state.data?.total, page, 20, handleClampPage);
  const step = selected ? currentStep(selected) : undefined;
  const conditionItems = selected ? registrationConditions(selected) : [];
  const closeModal = () => {
    if (pendingId !== undefined) return;
    setError("");
    setRegistrationOpen(false);
    setPreparationOpen(false);
    setExitReason(undefined);
    setIntakeOpen(false);
    setRecruitmentReviewOpen(false);
    setSelectedId(undefined);
    if (initialId !== undefined) {
      if (isExternalOnboardingOrigin(initialOrigin) && navigate) {
        navigate(initialOrigin.path);
      } else {
        onCloseInitial?.();
      }
    }
  };
  const modalTitle = selected?.person_name
    ? `入职办理 · ${selected.person_name}${selected.recruitment_number ? `（${selected.recruitment_number}）` : ""}`
    : selected?.recruitment_number
      ? `入职办理 · ${selected.recruitment_number}`
      : "入职办理";

  return <EntityListPage title="入职清单" showHeader={false} className="erp-sticky-list" filters={<FilterPanel
    onClear={hasFilters ? resetFilters : undefined}>
    <Input allowClear aria-label="搜索姓名或编号" placeholder="姓名或编号" style={{ width: 148 }}
      value={query} onChange={event => setFilters(prev => ({ ...prev, query: event.target.value, page: 1 }))} />
    <Select allowClear aria-label="办理状态" placeholder="办理状态" style={{ width: 112 }}
      value={processingFilter} options={processingOptions.map(value => ({ value }))}
      onChange={value => setFilters(prev => ({ ...prev, processingFilter: value, page: 1 }))} />
    <Select allowClear aria-label="合同签署情况" placeholder="合同签署情况" style={{ width: 132 }}
      value={contractFilter} options={contractOptions}
      onChange={value => setFilters(prev => ({ ...prev, contractFilter: value, page: 1 }))} />
    <Select allowClear aria-label="资料完整情况" placeholder="资料完整情况" style={{ width: 136 }}
      value={materialsFilter} onChange={value => setFilters(prev => ({ ...prev, materialsFilter: value, page: 1 }))} options={[
        ...materialStatuses.map(value => ({ value })),
        ...blockerGroups.slice(0, 2).flatMap(group =>
          group.codes.map(value => ({ value, label: blockerLabels[value] })),
        ),
      ]} />
    <Select allowClear aria-label="需求项目" placeholder="需求项目" style={{ width: 136 }}
      value={projectFilter} options={projects.map(value => ({ value }))}
      onChange={value => setFilters(prev => ({ ...prev, projectFilter: value, page: 1 }))} />
    <Button loading={refreshing} onClick={() => refresh("入职清单已刷新")}>刷新</Button>
    {canDispatchContracts && (
      <Button
        type="primary"
        disabled={selectedBatchList.length === 0 || selectedBatchList.length > MAX_BATCH_PEOPLE}
        onClick={() => {
          setSingleDispatchSeed(null);
          setBatchModalOpen(true);
        }}
      >
        {`批量发送合同 (已选 ${selectedBatchList.length} 人)`}
      </Button>
    )}
    {state.data && !state.error && <Typography.Text type="secondary">共 {state.data.total} 条</Typography.Text>}
  </FilterPanel>}>
    {canDispatchContracts && selectedBatchList.length > MAX_BATCH_PEOPLE && (
      <Alert type="warning" showIcon title={`单批最多选择 ${MAX_BATCH_PEOPLE} 人，当前已选 ${selectedBatchList.length} 人。`} />
    )}
    {state.error && <Alert type="error" title="无法读取入职清单" />}
    <Table<LocalOnboardingRow> sticky scroll={{ x: 1240 }} rowKey="id" loading={state.loading && selectedId === undefined} size="middle"
      dataSource={pageItems}
      rowSelection={canDispatchContracts ? {
        preserveSelectedRowKeys: true,
        selectedRowKeys: Object.keys(selectedBatchRows).map(Number),
        onChange: (keys, rows) => {
          const keySet = new Set(keys.map(Number));
          setSelectedBatchRows(prev => {
            const next: Record<number, BatchDispatchSeedPerson> = {};
            for (const [idStr, item] of Object.entries(prev)) {
              const id = Number(idStr);
              if (keySet.has(id)) next[id] = item;
            }
            for (const r of rows) {
              if (r && keySet.has(r.id)) {
                next[r.id] = {
                  itemKey: `onboarding-${r.id}`,
                  onboardingId: r.id,
                  personId: r.formal_registration?.person_id ?? null,
                  name: r.person_name || r.recruitment_number || `入职#${r.id}`,
                  employeeNo: r.employee_no || '',
                  scene: 'ONBOARDING',
                };
              }
            }
            return next;
          });
        },
      } : undefined}
      pagination={{
        current: page,
        pageSize: 20,
        total: state.data?.total ?? 0,
        showSizeChanger: false,
        onChange: nextPage => setFilters(prev => ({ ...prev, page: nextPage })),
      }}
      locale={{ emptyText: hasFilters ? "没有符合条件的入职记录" : "暂无入职记录" }} columns={[
        { title: "姓名", dataIndex: "person_name", width: 92, ellipsis: true, render: value => value || "—" },
        { title: "招聘编号", dataIndex: "recruitment_number", width: 164, ellipsis: true, render: value => value || "—" },
        { title: "需求项目", dataIndex: "project", width: 136, ellipsis: true, render: value => value || "—" },
        { title: "培训通过日期", dataIndex: "training_passed_date", width: 112, render: value => value || "—" },
        { title: "办理状态", width: 112, render: (_, row) => <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }}>{processingStatus(row)}</Tag> },
        { title: "飞书账号", width: 124, render: (_, row) => <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }} color={row.account.status === "activated" ? "green" : undefined}>{accountLabel(row)}</Tag> },
        { title: "资料完整情况", width: 120, render: (_, row) => {
          const status = materialsStatus(row);
          return <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }} color={status === "齐全" ? "green" : "orange"}>{status}</Tag>;
        } },
        { title: "建档结果", width: 120, render: (_, row) => row.registration_completed
          ? <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }} color="green">已建档</Tag>
          : <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }} color={row.account.abandoned_at ? "red" : "orange"}>{registrationStatus(row)}</Tag> },
        { title: "合同签署", width: 112, render: (_, row) => <Tag style={{ marginInlineEnd: 0, whiteSpace: "nowrap" }} color={row.contract_status === "signed" ? "green" : undefined}>
          {contractLabels[row.contract_status]}
        </Tag> },
        { title: "操作", width: 84, fixed: "right", render: (_, row) => <Button type="link"
          aria-label={`办理入职清单 ${row.id}`}
          onClick={() => { setError(""); setSelectedId(row.id); }}>办理</Button> },
      ]} />
    {selectedId !== undefined && <Modal open centered width={760}
      styles={{ body: { maxHeight: "calc(100vh - 220px)", overflowY: "auto", paddingRight: 8, paddingBottom: 16 } }}
      title={modalTitle}
      onCancel={closeModal}
      footer={preparationOpen ? null : <Button disabled={pendingId !== undefined} onClick={closeModal}>关闭</Button>}>
      {error && <Alert type="error" title={error} />}
      {readFailed && !refreshing && <Alert type="error" title={state.error ? "无法读取入职清单" : "当前记录不可用"}
        action={<Button onClick={state.error ? reloadList : fallbackSelected.reload}>重试读取</Button>} />}
      {!selected && refreshing && <Typography.Text>正在读取办理记录…</Typography.Text>}
      {selected && <div className="onboarding-dialog">
        <Alert className="onboarding-dialog__next" showIcon
          type={selected.account.abandoned_at || selected.training_terminated_at ? "warning" : processingStatus(selected) === "已完成" ? "success" : "info"}
          title={processingStatus(selected)} description={<div className="onboarding-dialog__next-content">
            {step?.message}
            {step?.action && step.label && <div><Button type="primary" loading={pendingId === selected.id}
              disabled={disabled || (step.action === "recruitment_review" && recruitmentReviewOpen)}
              onClick={() => executeCurrentStep(selected, step.action!)}>{step.label}</Button></div>}
          </div>} />
        {recruitmentReviewOpen && canManage && !selected.account.abandoned_at &&
          !selected.registration_completed && !selected.recruitment_link_verified &&
          <RecruitmentLinkReview row={selected} candidateUrl={candidateUrl} navigate={navigate}
            busy={disabled} onCancel={() => { setRecruitmentReviewOpen(false); setError(""); }}
            onConfirm={() => void simulate(selected, "verify_materials")} />}
        <section className="onboarding-dialog__summary" aria-label="入职概要">
          <div className="onboarding-dialog__summary-header">
            <h3 className="onboarding-dialog__heading">入职概要</h3>
            {selected.can_prepare && !preparationOpen && (
              <Button size="small" disabled={disabled} onClick={() => setPreparationOpen(true)}>
                维护入职意愿和任职信息
              </Button>
            )}
          </div>
          <Descriptions size="small"
            column={{ xs: 1, sm: 2 }} items={[
            { key: "recruitment", label: "招聘编号", children: selected.recruitment_number || "—" },
            { key: "employee", label: "员工编号", children: selected.employee_no || "—" },
            { key: "training", label: "培训通过日期", children: selected.training_passed_date || "—" },
            { key: "intent", label: "入职意愿", children: selected.hiring_intent === "DECLINED"
              ? "已记录不入职" : selected.hiring_confirmed ? "已确认入职" : "待确认" },
          ]} />
        </section>
        {selected.can_prepare && preparationOpen && (
          <OnboardingPreparationPanel key={selected.id} onboardingId={selected.id} busy={disabled} onSaved={reloadList} onCancel={() => setPreparationOpen(false)} />
        )}
        <OnboardingAnomalySection row={selected} busyIds={anomalyPendingIds} disabled={disabled} canManage={Boolean(selected.can_manage)}
          onRecheck={ids => void processAnomalies(ids, "recheck")}
          onResolve={ids => void processAnomalies(ids, "resolve")} />
        <details ref={accountDetailsRef} className="onboarding-account">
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
              {(selected.account_request || accountNotice?.id === selected.id) && <Button disabled={disabled} onClick={() => refresh("账号结果已刷新")}>刷新账号结果</Button>}
              {navigate && selected.account.status !== "activated" && (
                <Button {...spaLinkProps("/directory-sync", navigate)}>前往飞书同步中心</Button>
              )}
              {selected.can_simulate && canAdvance && step?.action === "simulate_account" && selected.account.status !== "activated" &&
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
            <Typography.Text strong>已完成</Typography.Text>
            {conditionItems.filter(item => !item.pending).map(item => <div className="onboarding-dialog__check" key={item.key}>
              <Typography.Text type="secondary">{item.label}</Typography.Text>
              <Tag color="green">{item.detail || "已完成"}</Tag>
            </div>)}
            {!conditionItems.some(item => !item.pending) && <Typography.Text type="secondary">暂无</Typography.Text>}
            <Typography.Text strong>待处理</Typography.Text>
            {conditionItems.filter(item => item.pending).map(item => <div className="onboarding-dialog__check" key={item.key}>
              <Typography.Text type="secondary">{item.label}</Typography.Text>
              <Space wrap size={[6, 4]}>
                <Tag color="orange">{item.detail || "待处理"}</Tag>
                {item.key === "account" && selected.can_request_account && (
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4, height: "auto" }}
                    disabled={disabled || selected.account_request?.state === "checking" || selected.account_request?.state === "queued"}
                    onClick={() => {
                      openAccountDetails();
                      void requestAccount(selected);
                    }}
                  >
                    办理/核对账号
                  </Button>
                )}
                {item.key === "account" && navigate && (
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4, height: "auto" }}
                    {...spaLinkProps("/directory-sync", navigate)}
                  >
                    去飞书同步中心
                  </Button>
                )}
                {item.key === "contract" && canDispatchContracts && !selected.training_terminated_at && !selected.exit && !selected.account.abandoned_at && (
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4, height: "auto" }}
                    disabled={disabled}
                    onClick={() => openSingleContractDispatch(selected)}
                  >
                    去发起电子合同
                  </Button>
                )}
              </Space>
            </div>)}
            {!conditionItems.some(item => item.pending) && <Typography.Text type="secondary">暂无</Typography.Text>}
          </div>
        </section>
        <Space wrap>
          {selected.formal_registration?.can_retry && <Button type="primary" disabled={disabled}
            onClick={() => void retryRegistration(selected)}>重新建档</Button>}
          {selected.formal_registration?.person_id && <Button
            {...spaLinkProps(`/people/${selected.formal_registration.person_id}`, navigate)}>查看人员档案</Button>}
          {selected.can_simulate && !selected.account.abandoned_at &&
            !selected.registration_completed && selected.hiring_confirmed &&
            selected.account.status === "activated" && selected.recruitment_link_verified &&
            <Button type="primary" disabled={disabled}
              onClick={() => { setError(""); setRegistrationOpen(true); }}>补充入职资料</Button>}
        </Space>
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
        {selected.training_account_exit && <Alert type="warning" showIcon
          title={"账号退出待办 #" + selected.training_account_exit.id}
          description={{
            verify_account: "原开通请求已发出，待核对真实结果。",
            verify_activation: "账号已有依据，待核实激活情况后继续。",
            pending_cleanup: "已确认未激活，待人事跟进清理。",
            awaiting_approval: "账号已激活，待飞书离职审批及实际移除。",
          }[selected.training_account_exit.state]} />}
        {selected.training_subsidy && <TrainingSubsidySummary subsidy={selected.training_subsidy}
          candidateId={selected.candidate_id} reload={reloadList} busy={disabled} />}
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
          {canDispatchContracts && selected.contract_status !== "signed" && !selected.training_terminated_at && !selected.exit && !selected.account.abandoned_at && (
            <div>
              <Button type="primary" size="small" disabled={disabled} onClick={() => openSingleContractDispatch(selected)}>
                发起电子合同
              </Button>
            </div>
          )}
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
        {selected.can_request_exit && (
          <div className="onboarding-dialog__danger-row">
            <Button danger disabled={disabled}
              onClick={() => { setError(""); setExitReason(""); }}>
              {selected.hiring_intent == null ? "确认不入职" : "办理退出"}
            </Button>
          </div>
        )}
      </div>}
    </Modal>}
    {intakeOpen && selected?.material_intake_id &&
      <SubmittedMaterialDialog intakeId={selected.material_intake_id} onSaved={reloadList} close={() => setIntakeOpen(false)} />}
    {exitReason !== undefined && selected?.can_request_exit && <Modal open centered
      title={selected.hiring_intent == null ? "确认不入职" : "确认退出办理"}
      okText="保存退出处理" confirmLoading={pendingId === selected.id}
      okButtonProps={{ disabled: disabled || !exitReason.trim(), danger: true }}
      onCancel={() => { if (pendingId === undefined) setExitReason(undefined); }}
      onOk={() => void requestExit(selected)}>
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        <Alert type="warning" showIcon title="保存后，本次入职将停止继续办理。" />
        {error && <Alert type="error" showIcon title={error} />}
        <Form layout="vertical">
          <Form.Item label="退出/不入职原因" required style={{ marginBottom: 0 }}>
            <Input.TextArea
              aria-label="确认不入职的依据"
              rows={3}
              value={exitReason}
              maxLength={200}
              placeholder="请填写退出或不入职的具体原因（如：候选人主动放弃、资料核验未通过等）"
              onChange={event => setExitReason(event.target.value)}
            />
          </Form.Item>
        </Form>
      </Space>
    </Modal>}
    {canDispatchContracts && (
      <ContractBatchDispatchModal
        open={batchModalOpen}
        entrySource="ONBOARDING_LIST"
        initialPeople={singleDispatchSeed ? [singleDispatchSeed] : selectedBatchList}
        onClose={() => {
          setBatchModalOpen(false);
          setSingleDispatchSeed(null);
        }}
        onDispatched={() => {
          if (!singleDispatchSeed) setSelectedBatchRows({});
          setSingleDispatchSeed(null);
          reloadList();
        }}
      />
    )}
  </EntityListPage>;
}
