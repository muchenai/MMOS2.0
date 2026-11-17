import { RecruitmentNumberReview } from "./RecruitmentNumberReview";
import { useState } from "react";
import { Alert, Button, Input, Modal, Space, Descriptions, Typography } from "antd";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { hrApi, type LocalTrainingAction, type LocalTrainingRow } from "./api";

const assessmentLabels = {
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
  const state = useResource(hrApi.localTrainingCandidates, { preserveDataOnReload: true, refreshOnPermissionsChanged: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [numberReviewOpen, setNumberReviewOpen] = useState(false);
  const [assessment, setAssessment] = useState<{
    row: LocalTrainingRow; action: Assessment; correction: boolean;
  }>();
  const [input, setInput] = useState("");
  const [reason, setReason] = useState("");
  const reserve = assessment?.action === "day_two_reserve";
  const validInput = reserve ? Boolean(input.trim()) : /^(?:[01](?:\.\d)?|2(?:\.0)?)$/.test(input.trim());

  function startAssessment(row: LocalTrainingRow, action: Assessment, correction = false) {
    setError("");
    setInput(correction ? row.subsidy_days ?? "" : "");
    setReason("");
    setAssessment({ row, action, correction });
  }

  async function submit(row: LocalTrainingRow, body: LocalTrainingAction) {
    setBusy(true);
    setError("");
    try {
      await hrApi.recordLocalTrainingAction(row.id, body);
      setAssessment(undefined);
      setNumberReviewOpen(false);
      state.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "操作失败，请核对当前培训记录。");
    } finally {
      setBusy(false);
    }
  }

  const disabled = busy || state.loading;
  const row = state.data?.find(item => item.id === candidateId);
  const completed = row && (row.onboarding_id || row.day_two_outcome || row.day_one_outcome === "eliminated");
  const awaitingOnboarding = row?.day_two_outcome === "passed" && !row.onboarding_id;
  const phase = completed ? "评定结果" : row?.day_one_passed ? "次日评定" : "首日评定";
  return <Modal open width={560} title={`培训评定 · ${candidateName}`} onCancel={() => { if (!busy) close(); }} footer={null}>
    {((error && !assessment) || state.error) && <Alert type="error" title={error || "无法读取培训记录"} />}
    {!row && !state.error && <Typography.Text>{state.loading ? "正在读取培训记录…" : "当前培训记录不可用"}</Typography.Text>}
    {row && <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Descriptions size="small" column={1} items={[
        { key: "number", label: "招聘编号", children: row.recruitment_number || "未填写" },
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
      {row.training_schedule?.issue && <Alert type="warning" title={scheduleIssues[row.training_schedule.issue]} />}
      <Typography.Title level={5}>{phase}</Typography.Title>
      {completed ? <>
        <Alert type={row.day_two_outcome === "passed" ? "success" : "info"} showIcon
          title={row.day_two_outcome === "eliminated" ? "次日淘汰" : row.day_two_outcome === "reserve" ? "培训储备" : row.day_two_outcome === "passed" || row.onboarding_id ? "两天培训已通过" : "首日淘汰"}
          description={row.subsidy_days != null ? `补贴 ${row.subsidy_days} 天，应发 ${row.subsidy_amount} 元` : row.reserve_requirement} />
        {awaitingOnboarding && <Alert type="warning" title="培训结果已保存，入职清单待生成"
          description={row.onboarding_link_issue ? onboardingLinkIssues[row.onboarding_link_issue] : "请核对招聘编号和入职清单关联。"}
          action={row.recruitment_number && (row.can_verify_number ?? row.can_edit) &&
            <Button disabled={disabled} onClick={() => { setError(""); setNumberReviewOpen(true); }}>核验招聘编号</Button>} />}
        {row.onboarding_id && <Button type="primary" href={`/hr/onboarding/${row.onboarding_id}`}>查看入职清单</Button>}
      </> : <>
        <Typography.Text type="secondary">{row.day_one_passed
          ? "首日已通过。已有次日结论时可以登记，也可以关闭后继续。"
          : "请按实际培训结果登记首日结论。"}</Typography.Text>
        {row.can_edit && !state.error && <>
          {row.day_one_passed && row.can_create_onboarding && !row.number_verified &&
            <Alert type="info" title="可以先登记次日结果，招聘编号核验后生成入职清单。" />}
          <Space wrap>
            {row.day_one_passed ? <>
              {row.can_create_onboarding && <Button disabled={disabled}
                onClick={() => void submit(row, { action: "day_two" })}>次日通过</Button>}
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_two_eliminated")}>次日淘汰</Button>
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_two_reserve")}>培训储备</Button>
            </> : <>
              <Button disabled={disabled} onClick={() => void submit(row, { action: "day_one" })}>首日通过</Button>
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_one_eliminated")}>首日淘汰</Button>
            </>}
          </Space>
        </>}
      </>}
      {numberReviewOpen && (row.can_verify_number ?? row.can_edit) && row.recruitment_number && awaitingOnboarding &&
        <RecruitmentNumberReview number={row.recruitment_number} busy={disabled}
          onCancel={() => setNumberReviewOpen(false)} onConfirm={() => void submit(row, { action: "verify" })} />}
      {row.can_correct && !state.error && <Button disabled={disabled}
        onClick={() => startAssessment(row, row.day_two_outcome ? "day_two_eliminated" : "day_one_eliminated", true)}>
        {row.day_two_outcome === "eliminated" || row.day_one_outcome === "eliminated" ? "更正补贴天数" : "更正为淘汰"}
      </Button>}
    </Space>}
    {assessment && <Modal open title={assessment.correction ? "更正培训结果" : assessmentLabels[assessment.action]} confirmLoading={busy}
      okText={assessment.correction ? "保存更正" : "保存评定"}
      okButtonProps={{ disabled: !validInput || (assessment.correction && !reason.trim()) }}
      onCancel={() => { if (!busy) { setAssessment(undefined); setError(""); } }}
      onOk={() => void submit(assessment.row, reserve
        ? { action: assessment.action, reserve_requirement: input.trim() }
        : {
          action: assessment.action,
          subsidy_days: input.trim(),
          ...(assessment.correction ? { correction_reason: reason.trim() } : {}),
        })}>
      {error && <Alert type="error" title={error} />}
      {reserve
        ? <Input value={input} onChange={event => setInput(event.target.value)}
            aria-label="分流要求" placeholder="填写分流要求" maxLength={200} />
        : <Input value={input} onChange={event => setInput(event.target.value)} inputMode="decimal"
            aria-label="实际补贴天数" placeholder="填写 0 到 2 天，最多一位小数" maxLength={8} />}
      {assessment.correction && <>
        {assessment.row.day_two_outcome === "passed" && assessment.row.onboarding_id && <Alert showIcon type="warning"
          title="保存后，尚未建档的入职清单将终止。" />}
        <Input.TextArea value={reason} onChange={event => setReason(event.target.value)}
          aria-label="更正原因" placeholder="填写更正原因" maxLength={200} />
      </>}
    </Modal>}
  </Modal>;
}
