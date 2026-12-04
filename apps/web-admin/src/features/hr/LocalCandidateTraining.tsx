import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { ProjectTrainingPanel } from "./ProjectTrainingPanel";
import { RecruitmentNumberReview } from "./RecruitmentNumberReview";
import type { TrainingRecord } from "./candidateSourceLabels";
import { useCallback, useState } from "react";
import { Alert, Button, Input, Modal, Select, Space, Tag, Typography } from "antd";
import { ApiError } from "../projects/api";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useResource } from "../projects/useResource";
import { hrApi, type LegacyTrainingHistoryCorrection, type LocalTrainingAction } from "./api";

type CorrectionAction = LegacyTrainingHistoryCorrection["action"];
type TrainingDay = 1 | 2 | 3;
type Outcome = "pending" | "passed" | "eliminated" | "reserve";

const dayNames: Record<TrainingDay, string> = { 1: "一", 2: "二", 3: "三" };

const scheduleIssues = {
  arrival_date_missing: "缺少到岗日期，请核对候选人来源。",
  calendar_company_unknown: "公司日历归属待核对，培训日期暂未确定。",
  calendar_incomplete: "公司日历有缺项，培训日期暂未确定。",
  next_workday_missing: "当前日历范围内没有可用的下一工作日。",
};

const onboardingLinkIssues = {
  number_missing: "请回候选人详情补录招聘编号，核验后生成入职清单。",
  number_unverified: "请核验招聘编号，核验后生成入职清单。",
  number_duplicate: "招聘编号重复，请核对候选人来源。",
  onboarding_conflict: "入职清单关联异常，请核对已有记录。",
};

function outcomeOptions(value: Outcome, canEliminate: boolean) {
  const options = [
    { value: "pending", label: "未评定", disabled: true },
    { value: "passed", label: "通过" },
    ...(canEliminate ? [{ value: "eliminated", label: "不通过（淘汰）" }] : []),
  ];
  if (!canEliminate && value === "eliminated") {
    options.push({ value: "eliminated", label: "不通过（淘汰）", disabled: true });
  }
  // 历史培训储备只在确实有这个结果时出现，不污染新评定下拉。
  if (value === "reserve") options.push({ value: "reserve", label: "培训储备（历史）", disabled: true });
  return options;
}

function OutcomeTag({ value }: { value: Outcome }) {
  if (value === "passed") return <Tag color="success">通过</Tag>;
  if (value === "eliminated") return <Tag color="error">淘汰</Tag>;
  if (value === "reserve") return <Tag color="default">培训储备（历史）</Tag>;
  return <Tag color="default">未评定</Tag>;
}

function InfoItem({ label, value }: { label: string; value: string }) {
  return <div style={{ minWidth: 0 }}>
    <div style={{ color: "rgba(0,0,0,.45)", fontSize: 12 }}>{label}</div>
    <Typography.Text style={{ fontSize: 13 }}>{value}</Typography.Text>
  </div>;
}

export function LocalCandidateTraining({ candidateId, candidateName, close }: {
  candidateId: number;
  candidateName: string;
  close: () => void;
}) {
  const load = useCallback((signal: AbortSignal) => hrApi.localTrainingCandidates(signal), []);
  const state = useResource(load, { preserveDataOnReload: true, refreshOnPermissionsChanged: true });
  const [busy, setBusy] = useState(false);
  const row = state.data?.find(item => item.id === candidateId);
  return <Modal open width={560} title={`培训评定 · ${candidateName}`} onCancel={() => { if (!busy) close(); }} footer={null}>
    {state.error ? <Alert type="error" title={state.error.message} /> : row ?
      <CandidateTrainingPanel row={row} busy={busy} setBusy={setBusy} loading={state.loading} saved={state.reload} /> :
      <Typography.Text>{state.loading ? "正在读取培训记录…" : "当前培训记录不可用"}</Typography.Text>}
  </Modal>;
}

export function CandidateTrainingPanel({ row, busy, setBusy, loading = false, saved }: {
  row: TrainingRecord;
  busy: boolean;
  setBusy: (value: boolean) => void;
  loading?: boolean;
  saved: () => void;
}) {
  if (row.training_flow === "project_v1") return <ProjectTrainingPanel row={{ ...row, project_training: row.project_training ?? null }} saved={saved} />;
  return <LegacyCandidateTrainingPanel row={row} busy={busy} setBusy={setBusy} loading={loading} saved={saved} />;
}

function LegacyCandidateTrainingPanel({ row, busy, setBusy, loading = false, saved }: {
  row: TrainingRecord;
  busy: boolean;
  setBusy: (value: boolean) => void;
  loading?: boolean;
  saved: () => void;
}) {
  const [error, setError] = useState("");
  const [numberReviewOpen, setNumberReviewOpen] = useState(false);
  const [correction, setCorrection] = useState<CorrectionAction>();
  const [eliminatingDay, setEliminatingDay] = useState<TrainingDay>();
  const [confirmingDay, setConfirmingDay] = useState<TrainingDay>();
  const [input, setInput] = useState("");
  const [reason, setReason] = useState("");
  const correctingPass = correction === "day_two_passed" || correction === "day_three_passed";
  const validInput = correctingPass || /^(?:[012](?:\.\d)?|3(?:\.0)?)$/.test(input.trim());

  function startCorrection(action: CorrectionAction) {
    setError("");
    setInput(row.subsidy_days ?? "");
    setReason("");
    setCorrection(action);
  }

  async function submitAction(body: LocalTrainingAction) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await hrApi.recordLocalTrainingAction(row.id, body);
      setNumberReviewOpen(false);
      setEliminatingDay(undefined);
      saved();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "操作失败，请核对当前培训记录。");
    } finally {
      setBusy(false);
    }
  }

  async function submitCorrection(body: LegacyTrainingHistoryCorrection) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await hrApi.correctLegacyTrainingHistory(row.id, body);
      setCorrection(undefined);
      saved();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "更正失败，请核对历史培训记录。");
    } finally {
      setBusy(false);
    }
  }

  const disabled = busy || loading;
  const awaitingOnboarding = row.day_two_outcome === "passed" &&
    (!(row.has_onboarding ?? row.onboarding_id) || Boolean(row.onboarding_link_issue));
  const canVerify = !row.formal && (row.can_verify_number ?? row.can_edit);
  const hasLegacyOutcome = Boolean(row.day_three_outcome || row.day_two_outcome || row.day_one_outcome === "eliminated");
  const legacyOutcome: Outcome = row.day_three_outcome
    ? row.day_three_outcome
    : row.day_two_outcome === "reserve"
      ? "reserve"
      : row.day_two_outcome
        ? row.day_two_outcome
        : row.day_one_outcome === "eliminated"
          ? "eliminated"
          : row.day_one_outcome === "passed"
            ? "passed"
            : "pending";
  const outcomeDayLabel = legacyOutcome === "passed" || legacyOutcome === "eliminated"
    ? row.day_three_outcome === legacyOutcome ? "第三天"
      : row.day_two_outcome === legacyOutcome ? "第二天" : "第一天"
    : "";
  const outcomeText = legacyOutcome === "pending" ? "尚未评定"
    : legacyOutcome === "reserve" ? "培训储备（历史）"
      : `${outcomeDayLabel}${legacyOutcome === "passed" ? "通过" : "淘汰"}`;
  const dayTwoValue = (
    "day_two_own_outcome" in row && row.day_two_own_outcome !== undefined
      ? row.day_two_own_outcome
      : row.day_two_outcome
  ) ?? "pending";
  const terminalLocked = row.day_three_outcome === "passed" || row.day_three_outcome === "eliminated";
  const days: { day: TrainingDay; label: string; date: string; value: Outcome }[] = [
    { day: 1, label: "第一天", date: row.training_schedule?.day_one ?? row.arrival_date ?? "待核对",
      value: (row.day_one_outcome ?? "pending") as Outcome },
    { day: 2, label: "第二天", date: row.training_schedule?.day_two ?? "待核对",
      value: dayTwoValue as Outcome },
    { day: 3, label: "第三天", date: row.training_schedule?.day_three ?? "待核对",
      value: (row.day_three_outcome ?? "pending") as Outcome },
  ];

  function onOutcomeChange(day: TrainingDay, value: string) {
    if (value === "passed") {
      setError("");
      setConfirmingDay(day);
    } else if (value === "eliminated") {
      setError("");
      setInput("");
      setEliminatingDay(day);
    }
  }

  return <>
    {error && !correction && <Alert type="error" showIcon title={error} />}
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <div>
        <Space wrap align="center" size={8}>
          <Typography.Title level={5} style={{ margin: 0 }}>逐日培训评定</Typography.Title>
          <OutcomeTag value={legacyOutcome} />
          <Typography.Text type="secondary">{outcomeText}</Typography.Text>
        </Space>
        <div style={{ marginTop: 6 }}>
          <Typography.Text type="secondary">按每天的实际结果选择通过或不通过</Typography.Text>
          <div style={{ marginTop: 2 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              第一天通过后进入次日评定，第二天或第三天通过后生成入职清单；选不通过需核定补贴天数（80 元/天，最多 3 天）。
            </Typography.Text>
          </div>
        </div>
      </div>

      <div style={{ border: "1px solid #f0f0f0", borderRadius: 8, overflow: "hidden" }}>
        {days.map(({ day, label, date, value }, index) => {
          const pending = value === "pending";
          return <div key={day} style={{
            display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12,
            padding: "12px 16px", background: pending ? "#fff" : "#fafafa",
            borderBottom: index < days.length - 1 ? "1px solid #f0f0f0" : undefined,
          }}>
            <div style={{ minWidth: 0 }}>
              <Typography.Text strong>{label}</Typography.Text>
              <div style={{ color: "rgba(0,0,0,.45)", fontSize: 12, marginTop: 2 }}>
                {date === "待核对" ? "日期待核对" : date}
              </div>
              {!pending && <div style={{ marginTop: 6 }}><OutcomeTag value={value} /></div>}
            </div>
            <Select
              size="small"
              aria-label={`${label}评定`}
              disabled={disabled || !row.can_edit || !pending || (terminalLocked && day < 3)}
              value={value}
              onChange={(next) => onOutcomeChange(day, next)}
              options={outcomeOptions(value, row.can_eliminate_first_day !== false || day !== 1)}
              placeholder="选择结果"
              style={{ width: 156 }}
            />
          </div>;
        })}
      </div>

      {row.training_schedule?.issue && <Typography.Text type="warning" style={{ fontSize: 12 }}>
        {scheduleIssues[row.training_schedule.issue]} 日期可在核对后补录，不影响结果登记。
      </Typography.Text>}

      {awaitingOnboarding && <Alert type="warning" showIcon title="培训结果已保存，入职清单待处理"
        description={row.formal && !row.number_verified
          ? "请在招聘来源核对编号，并等待重新读取。"
          : row.onboarding_link_issue ? onboardingLinkIssues[row.onboarding_link_issue] : "请核对招聘编号和入职清单关联。"}
        action={row.can_retry_training_link
          ? <Button disabled={disabled} onClick={() => void submitAction({ action: "retry_link" })}>重试入职关联</Button>
          : row.recruitment_number && canVerify &&
            <Button disabled={disabled} onClick={() => { setError(""); setNumberReviewOpen(true); }}>核验招聘编号</Button>} />}
      {row.onboarding_id && <Button type="primary" href={`/hr/onboarding/${row.onboarding_id}`}>查看入职清单</Button>}
      {row.training_subsidy && <TrainingSubsidySummary subsidy={row.training_subsidy}
        candidateId={row.id} reload={saved} busy={disabled} />}

      <div style={{ background: "#fafafa", borderRadius: 8, padding: "12px 16px" }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>办理信息</Typography.Text>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: "10px 16px", marginTop: 8 }}>
          {!row.formal && <InfoItem label="招聘编号" value={row.recruitment_number || "未填写"} />}
          <InfoItem label="编号状态" value={row.number_verified ? "已核验" : "待核验"} />
          {row.last_assessed_at && <InfoItem label="最近评定时间" value={formatDateTime(row.last_assessed_at)} />}
          {row.training_passed_date && <InfoItem label="培训通过日期" value={row.training_passed_date} />}
        </div>
      </div>

      {row.can_correct && hasLegacyOutcome && <Space wrap size={8}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>历史记录更正</Typography.Text>
        <Button size="small" disabled={disabled}
          onClick={() => startCorrection(row.day_three_outcome
            ? "day_three_eliminated"
            : row.day_two_outcome ? "day_two_eliminated" : "day_one_eliminated")}>
          {row.day_three_outcome === "eliminated" || row.day_two_outcome === "eliminated"
            ? "更正历史补贴天数" : "更正历史结果为淘汰"}
        </Button>
        {row.can_create_onboarding && row.day_one_passed && row.day_two_outcome && row.day_two_outcome !== "passed" &&
          <Button size="small" disabled={disabled}
            onClick={() => startCorrection(row.day_three_outcome ? "day_three_passed" : "day_two_passed")}>更正历史结果为通过</Button>}
      </Space>}

      {numberReviewOpen && canVerify && row.recruitment_number && awaitingOnboarding &&
        <RecruitmentNumberReview number={row.recruitment_number} busy={disabled}
          onCancel={() => setNumberReviewOpen(false)} onConfirm={() => void submitAction({ action: "verify" })} />}
    </Space>

    {confirmingDay !== undefined && <Modal open centered
      title={`确认第${dayNames[confirmingDay]}天评定通过`}
      confirmLoading={busy} okText="确认通过" cancelText="再想想"
      onCancel={() => { if (!busy) { setConfirmingDay(undefined); setError(""); } }}
      onOk={() => {
        const day = confirmingDay;
        setConfirmingDay(undefined);
        void submitAction({ action: day === 1 ? "day_one" : day === 2 ? "day_two" : "day_three" });
      }}>
      {error && <Alert type="error" title={error} />}
      <Alert type="info" showIcon title="通过后将办理入职清单；如需修改需要走更正流程。"
        description={`请确认第${dayNames[confirmingDay]}天实际培训结果为通过。`} />
    </Modal>}

    {eliminatingDay !== undefined && <Modal open centered
      title={`第${dayNames[eliminatingDay]}天不通过 · 核定补贴`}
      confirmLoading={busy} okText="保存评定"
      okButtonProps={{ disabled: !validInput }}
      onCancel={() => { if (!busy) { setEliminatingDay(undefined); setError(""); } }}
      onOk={() => void submitAction({
        action: eliminatingDay === 1
          ? "day_one_eliminated"
          : eliminatingDay === 2 ? "day_two_eliminated" : "day_three_eliminated",
        subsidy_days: input.trim(),
      })}>
      {error && <Alert type="error" title={error} />}
      <Input value={input} onChange={event => setInput(event.target.value)} inputMode="decimal"
        aria-label="实际补贴天数" placeholder="填写 0 到 3 天，最多一位小数" maxLength={8} />
    </Modal>}

    {correction && <Modal open centered title="更正历史培训结果" confirmLoading={busy}
      okText="保存更正"
      okButtonProps={{ disabled: !validInput || !reason.trim() }}
      onCancel={() => { if (!busy) { setCorrection(undefined); setError(""); } }}
      onOk={() => void submitCorrection({
        action: correction,
        ...(correctingPass ? {} : { subsidy_days: input.trim() }),
        correction_reason: reason.trim(),
      })}>
      {error && <Alert type="error" title={error} />}
      {correctingPass ? <Alert type="info" showIcon title="更正为通过后将核对入职关联；既有入职与补贴记录仍需单独核对。" /> :
        <Input value={input} onChange={event => setInput(event.target.value)} inputMode="decimal"
          aria-label="实际补贴天数" placeholder="填写 0 到 3 天，最多一位小数" maxLength={8} />}
      <>
        {row.day_two_outcome === "passed" && (row.has_onboarding || row.onboarding_id) && <Alert showIcon type="warning"
          title="保存后，尚未建档的入职清单将终止。" />}
        <Input.TextArea value={reason} onChange={event => setReason(event.target.value)}
          aria-label="更正原因" placeholder="填写更正原因" maxLength={200} />
      </>
    </Modal>}
  </>;
}
