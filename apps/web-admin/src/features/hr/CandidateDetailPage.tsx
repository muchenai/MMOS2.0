import { useCallback, useEffect, useRef, useState } from "react";
import { DetailPageHeader } from "@mmos/ui";
import { Alert, Button, Descriptions, Skeleton, Space, Tag, Typography } from "antd";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { ApiError } from "../projects/api";
import { hrApi, type CandidateDetail } from "./api";
import { candidateIssue, candidateTrainingPhase, candidateTrainingResult, formatSourceTime } from "./candidateSourceLabels";
import { useMutation, useResource } from "../projects/useResource";
import { CandidateProfileGroups } from "./CandidateProfileGroups";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";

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

export function CandidateDetailPage({ id, navigate }: { id: number; navigate: (path: string) => void }) {
  const load = useCallback((signal: AbortSignal) => hrApi.candidateDetail(id, signal, false), [id]);
  const record = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const [liveOverride, setLiveOverride] = useState<{ id: number; data: CandidateDetail }>();
  const [liveLoading, setLiveLoading] = useState(false);
  const [liveError, setLiveError] = useState<Error>();
  const liveController = useRef<AbortController | null>(null);
  const [trainingBusy, setTrainingBusy] = useState(false);
  const [assignScope, setAssignScope] = useState(false);
  const [material, setMaterial] = useState(false);
  const [link, setLink] = useState<string>();
  useEffect(() => () => {
    liveController.current?.abort();
  }, [id]);
  const candidate = (liveOverride?.id === id ? liveOverride.data : undefined) ?? record.data;
  const mutation = useMutation(record.deny);
  const busy = trainingBusy || mutation.pending;
  const reloadSnapshot = () => {
    liveController.current?.abort();
    setLiveOverride(undefined);
    setLiveError(undefined);
    setLiveLoading(false);
    record.reload();
  };
  const save = () => {
    setLink(undefined);
    reloadSnapshot();
  };
  const refreshLive = () => {
    liveController.current?.abort();
    const controller = new AbortController();
    liveController.current = controller;
    setLiveLoading(true);
    setLiveError(undefined);
    void hrApi.candidateDetail(id, controller.signal, true).then(
      data => {
        if (controller.signal.aborted) return;
        setLiveLoading(false);
        setLiveOverride({ id, data });
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        setLiveLoading(false);
        const resolved = error instanceof Error ? error : new Error("刷新来源资料失败");
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
          setLiveOverride(undefined);
          record.deny(resolved);
          return;
        }
        setLiveError(resolved);
      },
    );
  };
  const origin = useReturnOrigin(`candidate:${id}`);
  const backTarget =
    origin && /^\/people\/[1-9]\d*$/.test(origin.pathname)
      ? { label: "返回人员详情", path: origin.path }
      : { label: "返回候选人库", path: "/hr/candidates" };

  return <div className="hr-detail-page" style={{ overflowWrap: "anywhere" }}>
    <DetailPageHeader
      title={candidate?.name || "候选人详情"}
      back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
      description={candidate && <Space wrap>
        <Typography.Text>招聘编号 {displayValue(candidate.recruitment_number)}</Typography.Text>
        <Typography.Text type="secondary">培训阶段 {candidateTrainingPhase(candidate)}</Typography.Text>
        <Typography.Text type="secondary">当前展示本地已保存快照，点击右上角可实时刷新来源</Typography.Text>
      </Space>}
      actions={<Button aria-label="刷新来源资料" loading={liveLoading}
        disabled={busy || liveLoading || (record.loading && !candidate)} onClick={refreshLive}>刷新来源资料</Button>}
    />
    {record.error && <Alert type="error" showIcon title={record.error.message} />}
    {!candidate ? (
      record.loading
        ? <Skeleton active paragraph={{ rows: 8 }} aria-label="正在加载候选人详情" />
        : <Typography.Text type="secondary">候选人详情不可用</Typography.Text>
    ) : <>
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        {liveError && <Alert type="warning" showIcon
          title="本次刷新来源资料失败，当前保留已展示资料" description={liveError.message} />}
        {candidate.source_read?.state === "failed" && <Alert type="warning" showIcon
          title="本次来源读取失败，当前展示已保存资料" description={candidateIssue(candidate.source_read.error_code ?? "candidate_source_unavailable")} />}
        <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
          { key: "employee", label: "MMOS员工编号", children: displayValue(candidate.employee_no) },
          { key: "first", label: "第一天状态", children: candidate.first_day_status || "待确定" },
          { key: "result", label: "培训结果评定", children: candidateTrainingResult(candidate) },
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
              reloadSnapshot();
            })}>生成入职资料链接</Button>}
          {candidate.onboarding_id && <Button type="link" onClick={() => navigate(`/hr/onboarding/${candidate.onboarding_id}`)}>查看入职清单</Button>}
        </Space>
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
        {link && <Typography.Paragraph copyable>{link}</Typography.Paragraph>}
        <CandidateProfileGroups groups={candidate.detail_groups} navigate={navigate} />
        <CandidateTrainingPanel row={candidate} busy={trainingBusy} setBusy={setTrainingBusy}
          loading={record.loading} saved={save} navigate={navigate} />
      </Space>
      {assignScope && candidate.can_assign_scope && <TrainingScopeDialog candidate={candidate}
        expectedVersion={candidate.training_scope_version}
        close={() => setAssignScope(false)} saved={() => { setAssignScope(false); save(); }} />}
      {material && candidate.material_intake_id && <SubmittedMaterialDialog
        intakeId={candidate.material_intake_id} close={() => setMaterial(false)} onSaved={save} />}
    </>}
  </div>;
}

