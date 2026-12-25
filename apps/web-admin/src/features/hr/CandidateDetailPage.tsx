import { useCallback, useEffect, useRef, useState } from "react";
import { CopyOutlined } from "@ant-design/icons";
import { DetailPageHeader } from "@mmos/ui";
import { Alert, Button, message, Skeleton, Space, Tag, Typography } from "antd";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { CandidateTrainingPanel } from "./LocalCandidateTraining";
import { SubmittedMaterialDialog } from "./SubmittedMaterialDialog";
import { TrainingScopeDialog } from "./TrainingScopeDialog";
import { ApiError } from "../projects/api";
import { hrApi, type CandidateDetail } from "./api";
import {
  candidateIssue,
  candidateTrainingPhase,
  candidateTrainingResult,
  formatSourceTime,
  needsTrainingScopeVerification,
} from "./candidateSourceLabels";
import { useMutation, useResource } from "../projects/useResource";
import { CandidateProfileGroups } from "./CandidateProfileGroups";
import { CandidateTrainingAssessmentSelect } from "./CandidateTrainingAssessmentSelect";
import { usePersistedEntityState } from "../../shared/navigation/usePersistedState";
import { useReturnOrigin } from "../../shared/navigation/pilotNavigation";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import "./candidate-detail.css";

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) {
    return value.length ? value.map((item) => displayValue(item)).join("、") : "—";
  }
  if (typeof value === "object") {
    const entries = Object.values(value as Record<string, unknown>)
      .map((item) => displayValue(item))
      .filter((text) => text && text !== "—");
    return entries.length ? entries.join(" / ") : "—";
  }
  return String(value);
}

function findDetailField(candidate: CandidateDetail, groupKey: string, fieldKey: string) {
  const group = candidate.detail_groups.find((item) => item.key === groupKey);
  return group?.fields.find((item) => item.key === fieldKey);
}

function formatCompactUpdateTime(value: string | null | undefined): string {
  const formatted = formatSourceTime(value);
  if (!formatted || formatted === "—") return "—";
  return /^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}$/.test(formatted) ? formatted.slice(5) : formatted;
}

function resolveTrainingTone(candidate: CandidateDetail): "success" | "warning" | "danger" | "neutral" {
  const result = candidateTrainingResult(candidate);
  if (candidate.project_training?.overdue) return "danger";
  if (candidate.project_training?.state === "eliminated" || result.includes("淘汰")) return "danger";
  if (candidate.project_training?.state === "passed" || result === "通过" || result.includes("通过")) {
    return "success";
  }
  if (
    candidate.first_day_status === "岗前培训中放弃" ||
    candidate.first_day_status?.startsWith("放弃到岗") ||
    result === "待评定" ||
    result === "待确定"
  ) {
    return "warning";
  }
  return "neutral";
}

function resolveTrainingDeadline(candidate: CandidateDetail): string {
  if (candidate.training_flow === "project_v1") {
    if (candidate.project_training?.deadline_on) {
      return `${candidate.project_training.deadline_on} 18:00`;
    }
    return candidate.project_training ? "工作日历待补齐" : "待签退";
  }
  return (
    candidate.training_schedule?.day_three ??
    candidate.training_schedule?.day_two ??
    candidate.training_passed_date ??
    "待核对"
  );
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
  const [link, setLink] = useState<{ url: string; expiresAt: string | null }>();
  const [linkCopied, setLinkCopied] = useState(false);
  const copyLink = async () => {
    if (!link) return;
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(link.url);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (!copied && typeof document !== "undefined") {
      try {
        const textarea = document.createElement("textarea");
        textarea.value = link.url;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        copied = document.execCommand("copy");
        document.body.removeChild(textarea);
      } catch {
        copied = false;
      }
    }
    if (copied) {
      setLinkCopied(true);
      window.setTimeout(() => setLinkCopied(false), 1800);
    } else {
      setLinkCopied(false);
      message.warning("复制失败，请手动选中上方链接复制");
    }
  };
  const [activeTab, setActiveTab] = usePersistedEntityState<string>(
    "detail.candidate.tab",
    id,
    "basic",
    {
      normalize: (raw, fallback) => {
        if (typeof raw !== "string" || !raw) return fallback;
        return raw === "overview" ? "basic" : raw;
      },
    },
  );
  useEffect(
    () => () => {
      liveController.current?.abort();
    },
    [id],
  );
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
      (data) => {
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

  const confirmedProject = candidate?.training_project_name || candidate?.training_department_name;
  const displayProject = confirmedProject || candidate?.project || "待核对";
  const arrivalDate = candidate?.arrival_date ?? candidate?.source?.arrival_date;
  const trainingTone = candidate ? resolveTrainingTone(candidate) : "neutral";
  const trainingPhaseText = candidate ? candidateTrainingPhase(candidate) : "待确定";
  const trainingResultText = candidate ? candidateTrainingResult(candidate) : "待确定";
  const compactUpdatedAt = formatCompactUpdateTime(
    candidate?.source_read?.read_at ?? candidate?.last_source_read_at,
  );

  const onboardingStatusField = candidate ? findDetailField(candidate, "onboarding", "onboarding_status") : undefined;
  const onboardingSummaryField = candidate ? findDetailField(candidate, "onboarding", "onboarding_summary") : undefined;
  const personLinkField = candidate ? findDetailField(candidate, "onboarding", "person_link") : undefined;

  const onboardingStatusLabel = !candidate
    ? "—"
    : onboardingStatusField?.redacted
      ? "无查看权限"
      : typeof onboardingStatusField?.value === "string" && onboardingStatusField.value
        ? onboardingStatusField.value
        : candidate.onboarding_id
          ? "已生成入职清单"
          : candidate.onboarding_link_issue
            ? "入职待核对"
            : "待进入入职";

  const summaryObj =
    onboardingSummaryField &&
    !onboardingSummaryField.redacted &&
    onboardingSummaryField.value &&
    typeof onboardingSummaryField.value === "object" &&
    !Array.isArray(onboardingSummaryField.value)
      ? (onboardingSummaryField.value as Record<string, unknown>)
      : undefined;

  const materialsStatusLabel = !candidate
    ? "—"
    : onboardingSummaryField?.redacted
      ? "无查看权限"
      : summaryObj?.materials === "COMPLETE"
        ? "资料完整"
        : summaryObj?.materials === "INCOMPLETE"
          ? "资料不全"
          : summaryObj?.materials === "SUBMITTED" || candidate.material_intake_id
            ? "已提交"
            : candidate.can_issue_material_link
              ? "待本人提交"
              : "—";

  const linkedPersonId =
    personLinkField &&
    !personLinkField.redacted &&
    typeof personLinkField.value === "number" &&
    Number.isInteger(personLinkField.value) &&
    personLinkField.value > 0
      ? personLinkField.value
      : undefined;

  const quickActionButtons = candidate ? (
    <>
      {candidate.can_assign_scope && (
        <Button disabled={busy} onClick={() => setAssignScope(true)}>
          {needsTrainingScopeVerification(candidate) ? "核对培训归属" : "修改培训归属"}
        </Button>
      )}
      {candidate.material_intake_id && (
        <Button disabled={busy} onClick={() => setMaterial(true)}>
          查看入职资料
        </Button>
      )}
      {candidate.can_issue_material_link && !candidate.material_intake_id && (
        <Button
          disabled={trainingBusy}
          loading={mutation.pending}
          onClick={() =>
            void mutation.run(
              () => hrApi.issueOnboardingMaterialsLink(id),
              (receipt) => {
                setLink({ url: new URL(receipt.path, window.location.origin).href, expiresAt: receipt.expires_at ?? null });
                setLinkCopied(false);
                reloadSnapshot();
              },
            )
          }
        >
          生成入职资料链接
        </Button>
      )}
      {candidate.onboarding_id && (
        <Button disabled={busy} onClick={() => navigate(`/hr/onboarding/${candidate.onboarding_id}`)}>
          查看入职清单
        </Button>
      )}
    </>
  ) : null;

  return (
    <div className="hr-detail-page cd-screen" style={{ overflowWrap: "anywhere" }}>
      <DetailPageHeader
        title={candidate?.name || "候选人详情"}
        back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
        description={
          candidate && (
            <div className="cd-header-meta">
              <Typography.Text>招聘编号 {displayValue(candidate.recruitment_number)}</Typography.Text>
              <Typography.Text>MMOS员工编号 {displayValue(candidate.employee_no)}</Typography.Text>
              <Tag color={trainingTone === "danger" ? "error" : trainingTone === "success" ? "success" : "processing"}>
                {trainingPhaseText}
              </Tag>
              {candidate.project_training?.overdue && <Tag color="error">逾期未评定</Tag>}
              <Typography.Text type="secondary">
                {compactUpdatedAt === "—" ? "暂未同步来源" : `更新于 ${compactUpdatedAt}`}
              </Typography.Text>
            </div>
          )
        }
        actions={
          <div className="cd-header-actions">
            {quickActionButtons}
            {candidate && (
              <CandidateTrainingAssessmentSelect
                candidate={candidate}
                busy={busy}
                setBusy={setTrainingBusy}
                disabled={record.loading || liveLoading}
                saved={save}
              />
            )}
            <Button
              aria-label="刷新来源资料"
              loading={liveLoading}
              disabled={busy || liveLoading || record.loading}
              onClick={refreshLive}
            >
              刷新来源资料
            </Button>
          </div>
        }
      />
      {record.error && <Alert type="error" showIcon title={record.error.message} />}
      {!candidate ? (
        record.loading ? (
          <Skeleton active paragraph={{ rows: 8 }} aria-label="正在加载候选人详情" />
        ) : (
          <Typography.Text type="secondary">候选人详情不可用</Typography.Text>
        )
      ) : (
        <>
          <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
            {liveError && (
              <Alert
                type="warning"
                showIcon
                title="本次刷新来源资料失败，当前保留已展示资料"
                description={liveError.message}
              />
            )}
            {candidate.source_read?.state === "failed" && (
              <Alert
                type="warning"
                showIcon
                title="本次来源读取失败，当前展示已保存资料"
                description={candidateIssue(candidate.source_read.error_code ?? "candidate_source_unavailable")}
              />
            )}
            {candidate.source_issues.length > 0 && (
              <Space wrap>
                {candidate.source_issues.map((issue) => (
                  <Tag key={issue} color="orange">
                    {candidateIssue(issue)}
                  </Tag>
                ))}
              </Space>
            )}
            {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
            {link && (
              <Alert
                type="success"
                showIcon
                title="入职资料填写链接已生成"
                description={
                  <Space orientation="vertical" size={4} style={{ width: "100%", minWidth: 0 }}>
                    <Space align="center" wrap style={{ width: "100%", minWidth: 0 }}>
                      <Typography.Text code style={{ maxWidth: "100%", wordBreak: "break-all", whiteSpace: "normal" }}>
                        {link.url}
                      </Typography.Text>
                      <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => void copyLink()}>
                        {linkCopied ? "已复制链接" : "一键复制链接"}
                      </Button>
                    </Space>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {link.expiresAt ? `有效至 ${formatDateTime(link.expiresAt)}，请发给候选人本人填写。` : "请发给候选人本人填写。"}
                    </Typography.Text>
                  </Space>
                }
              />
            )}

            <section className="cd-summary-strip" aria-label="核心重点概览">
              <dl className="cd-summary-grid">
                <div className="cd-summary-item">
                  <dt>需求项目</dt>
                  <dd>
                    <span className="cd-summary-main">{displayProject}</span>
                    {confirmedProject && candidate.project && confirmedProject !== candidate.project && (
                      <span className="cd-summary-sub">来源：{candidate.project}</span>
                    )}
                  </dd>
                </div>

                <div className="cd-summary-item">
                  <dt>应聘岗位</dt>
                  <dd>
                    <span className="cd-summary-main">{displayValue(candidate.role)}</span>
                  </dd>
                </div>

                <div className="cd-summary-item">
                  <dt>到岗日期</dt>
                  <dd>
                    <span className="cd-summary-main">{displayValue(arrivalDate)}</span>
                  </dd>
                </div>

                <div className="cd-summary-item">
                  <dt>培训阶段与截止日</dt>
                  <dd>
                    <span className="cd-summary-main">
                      {trainingPhaseText === trainingResultText ? (
                        <span>{trainingResultText}</span>
                      ) : (
                        <>
                          {trainingPhaseText} · <span>{trainingResultText}</span>
                        </>
                      )}
                    </span>
                    <span
                      className={`cd-summary-sub${
                        candidate.project_training?.overdue ? " cd-summary-sub--danger" : ""
                      }`}
                    >
                      截止 {resolveTrainingDeadline(candidate)}
                    </span>
                  </dd>
                </div>

                <div className="cd-summary-item">
                  <dt>入职与主库衔接</dt>
                  <dd>
                    <span className="cd-summary-main">
                      {materialsStatusLabel !== "—"
                        ? `${onboardingStatusLabel} · ${materialsStatusLabel}`
                        : onboardingStatusLabel}
                    </span>
                    <span className="cd-summary-sub">
                      {personLinkField?.redacted ? (
                        <Typography.Text type="secondary">无查看权限</Typography.Text>
                      ) : linkedPersonId ? (
                        <Typography.Link {...spaLinkProps(`/people/${linkedPersonId}`, navigate)}>
                          查看人员档案
                        </Typography.Link>
                      ) : (
                        "主库待关联"
                      )}
                    </span>
                  </dd>
                </div>
              </dl>
            </section>

            <CandidateProfileGroups
              groups={candidate.detail_groups}
              navigate={navigate}
              activeTab={activeTab}
              onTabChange={setActiveTab}
              trainingContent={
                <CandidateTrainingPanel
                  row={candidate}
                  busy={trainingBusy}
                  setBusy={setTrainingBusy}
                  loading={record.loading}
                  saved={save}
                  navigate={navigate}
                />
              }
            />
          </Space>
          {assignScope && candidate.can_assign_scope && (
            <TrainingScopeDialog
              candidate={candidate}
              expectedVersion={candidate.training_scope_version}
              close={() => setAssignScope(false)}
              saved={() => {
                setAssignScope(false);
                save();
              }}
            />
          )}
          {material && candidate.material_intake_id && (
            <SubmittedMaterialDialog
              intakeId={candidate.material_intake_id}
              close={() => setMaterial(false)}
              onSaved={save}
            />
          )}
        </>
      )}
    </div>
  );
}
