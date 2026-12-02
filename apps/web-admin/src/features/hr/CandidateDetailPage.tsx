import { useCallback, useState } from "react";
import { DetailPageHeader } from "@mmos/ui";
import { Alert, Button, Descriptions, Space, Tag, Typography } from "antd";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { hrApi, type CandidateDetail } from "./api";
import { candidateIssue, candidateTrainingPhase, formatSourceTime } from "./candidateSourceLabels";
import { useMutation } from "../projects/useResource";
import { useResource } from "../projects/useResource";
import { CandidateProfileGroups } from "./CandidateProfileGroups";

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) {
    return value.length ? value.map(item => displayValue(item)).join("、") : "—";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

function trainingResult(candidate: Pick<CandidateDetail,
  "training_flow" | "project_training" | "day_one_outcome" | "day_two_outcome" | "onboarding_link_issue">) {
  if (candidate.training_flow === "project_v1") {
    const state = candidate.project_training?.state;
    if (state === "training") return "培训中";
    if (state === "passed") return "通过";
    if (state === "eliminated") return "淘汰";
    return "待项目签退";
  }
  if (candidate.day_one_outcome === "eliminated" && !candidate.day_two_outcome) return "旧版首日淘汰（历史）";
  if (candidate.day_two_outcome === "passed" && candidate.onboarding_link_issue) return "旧版通过 · 入职待核对（历史）";
  const result = candidate.day_two_outcome;
  return result ? ({
    passed: "旧版培训通过（历史）",
    eliminated: "旧版培训淘汰（历史）",
    reserve: "培训储备（历史）",
  }[result] ?? "待评定") : "待评定";
}

export function CandidateDetailPage({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const load = useCallback((signal: AbortSignal) => hrApi.candidateDetail(id, signal, true), [id]);
  const record = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [assignScope, setAssignScope] = useState(false);
  const [material, setMaterial] = useState(false);
  const [link, setLink] = useState<string>();
  const candidate = record.data;
  const mutation = useMutation(record.deny);
  const busy = trainingBusy || mutation.pending;
  const save = () => { setLink(undefined); record.reload(); };

  return <div className="hr-detail-page" style={{ overflowWrap: "anywhere" }}>
    <DetailPageHeader
      title={candidate?.name || "候选人详情"}
      back={{ label: "返回候选人库", onClick: () => navigate("/hr/candidates") }}
      description={candidate && <Space wrap>
        <Typography.Text>招聘编号 {displayValue(candidate.recruitment_number)}</Typography.Text>
        <Typography.Text type="secondary">培训阶段 {candidateTrainingPhase(candidate)}</Typography.Text>
      </Space>}
      actions={<Button aria-label="刷新来源资料" loading={record.loading}
        disabled={busy || record.loading} onClick={record.reload}>刷新来源资料</Button>}
    />
    {record.error && <Alert type="error" showIcon title={record.error.message} />}
    {!candidate ? <Typography.Text type="secondary">{record.loading ? "正在读取候选人详情…" : "候选人详情不可用"}</Typography.Text> : <>
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        {candidate.source_read?.state === "failed" && <Alert type="warning" showIcon
          title="本次来源读取失败，当前展示已保存资料" description={candidateIssue(candidate.source_read.error_code ?? "candidate_source_unavailable")} />}
        <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
          { key: "employee", label: "MMOS员工编号", children: displayValue(candidate.employee_no) },
          { key: "first", label: "第一天状态", children: displayValue(candidate.first_day_status) },
          { key: "result", label: "培训结果评定", children: trainingResult(candidate) },
          { key: "readState", label: "最近读取结果", children: candidate.source_read?.state === "live" ? "本次读取成功"
            : candidate.source_read?.state === "failed" ? "本次读取失败" : "使用已保存资料" },
          { key: "read", label: "来源读取时间", children: formatSourceTime(candidate.source_read?.read_at ?? candidate.last_source_read_at) },
        ]} />
        {candidate.source_issues.length > 0 && <Space wrap>
          {candidate.source_issues.map(issue => <Tag key={issue} color="orange">{candidateIssue(issue)}</Tag>)}
        </Space>}
        <Space wrap>
          {candidate.can_assign_scope && <Button disabled={busy} onClick={() => setAssignScope(true)}>核对培训归属</Button>}
          {candidate.material_intake_id && <Button disabled={busy} onClick={() => setMaterial(true)}>查看入职资料</Button>}
          {candidate.can_issue_material_link && !candidate.material_intake_id && <Button disabled={trainingBusy}
            loading={mutation.pending} onClick={() => void mutation.run(() => hrApi.issueOnboardingMaterialsLink(id), receipt => {
              setLink(new URL(receipt.path, window.location.origin).href);
              record.reload();
            })}>生成入职资料链接</Button>}
          {candidate.onboarding_id && <Button type="link" onClick={() => navigate(`/hr/onboarding/${candidate.onboarding_id}`)}>查看入职清单</Button>}
        </Space>
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
        {link && <Typography.Paragraph copyable>{link}</Typography.Paragraph>}
        <CandidateProfileGroups groups={candidate.detail_groups} />
        <CandidateTrainingPanel row={candidate} busy={trainingBusy} setBusy={setTrainingBusy}
          loading={record.loading} saved={save} />
      </Space>
      {assignScope && candidate.can_assign_scope && <TrainingScopeDialog candidate={candidate}
        expectedVersion={candidate.training_scope_version}
        close={() => setAssignScope(false)} saved={() => { setAssignScope(false); save(); }} />}
      {material && candidate.material_intake_id && <SubmittedMaterialDialog
        intakeId={candidate.material_intake_id} close={() => setMaterial(false)} onSaved={save} />}
    </>}
  </div>;
}

