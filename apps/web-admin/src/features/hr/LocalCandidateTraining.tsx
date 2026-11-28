import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { ProjectTrainingPanel } from "./ProjectTrainingPanel";
import { RecruitmentNumberReview } from "./RecruitmentNumberReview";
import { candidateTrainingPhase, type TrainingRecord } from "./candidateSourceLabels";
import { useCallback, useState } from "react";
import { Alert, Button, Input, Modal, Space, Descriptions, Typography } from "antd";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { hrApi, type LocalTrainingAction } from "./api";

const assessmentLabels = {
  day_two: "次日通过",
  day_one_eliminated: "首日淘汰",
  day_two_eliminated: "次日淘汰",
  day_two_reserve: "培训储备",
} as const;
type Assessment = keyof typeof assessmentLabels;

const assessmentTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "short", timeStyle: "short", timeZone: "Asia/Shanghai",
});

const scheduleIssues = {
  arrival_date_missing: "缺少到岗日期，请核对候选人来源。",
  calendar_company_unknown: "公司日历归属待核对，次日培训日期暂未确定。",
  calendar_incomplete: "公司日历有缺项，次日培训日期暂未确定。",
  next_workday_missing: "当前日历范围内没有可用的下一工作日。",
};

const onboardingLinkIssues = {
  number_missing: "请回候选人详情补录招聘编号，核验后生成入职清单。",
  number_unverified: "请核验招聘编号，核验后生成入职清单。",
  number_duplicate: "招聘编号重复，请核对候选人来源。",
  onboarding_conflict: "入职清单关联异常，请核对已有记录。",
};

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
  const [assessment, setAssessment] = useState<{
    action: Assessment; correction: boolean;
  }>();
  const [input, setInput] = useState("");
  const [reason, setReason] = useState("");
  const reserve = assessment?.action === "day_two_reserve";
  const correctingPass = assessment?.action === "day_two";
  const validInput = correctingPass || (reserve ? Boolean(input.trim()) : /^(?:[01](?:\.\d)?|2(?:\.0)?)$/.test(input.trim()));

  function startAssessment(action: Assessment, correction = false) {
    setError("");
    setInput(correction ? row.subsidy_days ?? "" : "");
    setReason("");
    setAssessment({ action, correction });
  }

  async function submit(body: LocalTrainingAction) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await hrApi.recordLocalTrainingAction(row.id, body);
      setAssessment(undefined);
      setNumberReviewOpen(false);
      saved();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "操作失败，请核对当前培训记录。");
    } finally {
      setBusy(false);
    }
  }

  const disabled = busy || loading;
  const phase = candidateTrainingPhase(row);
  const awaitingOnboarding = row.day_two_outcome === "passed" &&
    (!(row.has_onboarding ?? row.onboarding_id) || Boolean(row.onboarding_link_issue));
  const canVerify = !row.formal && (row.can_verify_number ?? row.can_edit);
  return <>
    {error && !assessment && <Alert type="error" title={error} />}
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Title level={5}>{phase}</Typography.Title>
      {phase === "评定结果" ? <>
        <Alert type={row.day_two_outcome === "passed" ? "success" : "info"} showIcon
          title={row.day_two_outcome === "eliminated" ? "次日淘汰" : row.day_two_outcome === "reserve" ? "培训储备" : row.day_two_outcome === "passed" || row.has_onboarding || row.onboarding_id ? "两天培训已通过" : "首日淘汰"}
          description={row.reserve_requirement} />
        {awaitingOnboarding && <Alert type="warning" title="培训结果已保存，入职清单待生成"
          description={row.formal && !row.number_verified
            ? "请在招聘来源核对编号，并等待重新读取。"
            : row.onboarding_link_issue ? onboardingLinkIssues[row.onboarding_link_issue] : "请核对招聘编号和入职清单关联。"}
          action={row.can_retry_training_link
            ? <Button disabled={disabled} onClick={() => void submit({ action: "retry_link" })}>重试入职关联</Button>
            : row.recruitment_number && canVerify &&
              <Button disabled={disabled} onClick={() => { setError(""); setNumberReviewOpen(true); }}>核验招聘编号</Button>} />}
        {row.onboarding_id && <Button type="primary" href={`/hr/onboarding/${row.onboarding_id}`}>查看入职清单</Button>}
      </> : <>
        {row.can_edit && <Typography.Text type="secondary">{row.day_one_passed
          ? "首日已通过。已有次日结论时可以登记，也可以关闭后继续。"
          : "请按实际培训结果登记首日结论。"}</Typography.Text>}
        {row.can_edit && <>
          {row.day_one_passed && row.can_create_onboarding && !row.number_verified &&
            <Alert type="info" title="可以先登记次日结果，招聘编号核验后生成入职清单。" />}
          <Space wrap>
            {row.day_one_passed ? <>
              {row.can_create_onboarding && <Button disabled={disabled}
                onClick={() => void submit({ action: "day_two" })}>次日通过</Button>}
              <Button disabled={disabled} onClick={() => startAssessment("day_two_eliminated")}>次日淘汰</Button>
              <Button disabled={disabled} onClick={() => startAssessment("day_two_reserve")}>培训储备</Button>
            </> : <>
              <Button disabled={disabled} onClick={() => void submit({ action: "day_one" })}>首日通过</Button>
              {!row.formal && row.can_eliminate_first_day !== false && <Button disabled={disabled} onClick={() => startAssessment("day_one_eliminated")}>首日淘汰</Button>}
            </>}
          </Space>
        </>}
      </>}
      {row.training_subsidy && <TrainingSubsidySummary subsidy={row.training_subsidy}
        candidateId={row.id} reload={saved} busy={disabled} />}
      {numberReviewOpen && canVerify && row.recruitment_number && awaitingOnboarding &&
        <RecruitmentNumberReview number={row.recruitment_number} busy={disabled}
          onCancel={() => setNumberReviewOpen(false)} onConfirm={() => void submit({ action: "verify" })} />}
      {row.can_correct && (row.day_two_outcome || row.can_eliminate_first_day !== false) && <Button disabled={disabled}
        onClick={() => startAssessment(row.day_two_outcome ? "day_two_eliminated" : "day_one_eliminated", true)}>
        {row.day_two_outcome === "eliminated" || row.day_one_outcome === "eliminated" ? "更正补贴天数" : "更正为淘汰"}
      </Button>}
      {row.can_correct && row.can_create_onboarding && row.day_one_passed && row.day_two_outcome && row.day_two_outcome !== "passed" && <Button disabled={disabled}
        onClick={() => startAssessment("day_two", true)}>更正为次日通过</Button>}
      {row.training_schedule?.issue && <Alert type="warning" title={scheduleIssues[row.training_schedule.issue]} />}
      <Descriptions size="small" column={row.formal ? 2 : 1} items={[
        ...(!row.formal ? [{ key: "number", label: "招聘编号", children: row.recruitment_number || "未填写" }] : []),
        { key: "verified", label: "编号状态", children: row.number_verified ? "已核验" : "待核验" },
        { key: "firstDay", label: "首日培训日期", children: row.training_schedule?.day_one ?? row.arrival_date ?? "待核对" },
        { key: "secondDay", label: "次日计划培训日期", children: row.training_schedule?.day_two ?? "待核对" },
        ...(row.last_assessed_at ? [{
          key: "assessedAt", label: "最近评定时间", children: assessmentTime.format(new Date(row.last_assessed_at)),
        }] : []),
        ...(row.training_passed_date ? [{
          key: "passedDate", label: "培训通过日期", children: row.training_passed_date,
        }] : []),
      ]} />
    </Space>
    {assessment && <Modal open centered title={assessment.correction ? "更正培训结果" : assessmentLabels[assessment.action]} confirmLoading={busy}
      okText={assessment.correction ? "保存更正" : "保存评定"}
      okButtonProps={{ disabled: !validInput || (assessment.correction && !reason.trim()) }}
      onCancel={() => { if (!busy) { setAssessment(undefined); setError(""); } }}
      onOk={() => void submit(correctingPass
        ? { action: "day_two", correction_reason: reason.trim() }
        : reserve
        ? { action: assessment.action, reserve_requirement: input.trim() }
        : {
          action: assessment.action,
          subsidy_days: input.trim(),
          ...(assessment.correction ? { correction_reason: reason.trim() } : {}),
        })}>
      {error && <Alert type="error" title={error} />}
      {correctingPass ? <Alert type="info" showIcon title="按更正后的结果核对入职关联。已有入职及补贴记录需继续核对。" /> : reserve
        ? <Input value={input} onChange={event => setInput(event.target.value)}
            aria-label="分流要求" placeholder="填写分流要求" maxLength={200} />
        : <Input value={input} onChange={event => setInput(event.target.value)} inputMode="decimal"
            aria-label="实际补贴天数" placeholder="填写 0 到 2 天，最多一位小数" maxLength={8} />}
      {assessment.correction && <>
        {row.day_two_outcome === "passed" && (row.has_onboarding || row.onboarding_id) && <Alert showIcon type="warning"
          title="保存后，尚未建档的入职清单将终止。" />}
        <Input.TextArea value={reason} onChange={event => setReason(event.target.value)}
          aria-label="更正原因" placeholder="填写更正原因" maxLength={200} />
      </>}
    </Modal>}
  </>;
}
