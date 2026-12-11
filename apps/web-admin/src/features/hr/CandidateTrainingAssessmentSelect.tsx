import { useEffect, useState } from "react";
import { Select, Tooltip } from "antd";
import { ApiError } from "../projects/api";
import { hrApi, type CandidateDetail, type LocalTrainingAction } from "./api";
import { candidateTrainingResult } from "./candidateSourceLabels";
import { ProjectTrainingConfirmModal, ProjectTrainingEliminateModal } from "./ProjectTrainingModals";
import { LegacyTrainingConfirmModal, LegacyTrainingEliminateModal } from "./LegacyTrainingModals";
import {
  LEGACY_DAY_NAMES,
  resolveActiveProjectTrainingDay,
  resolveLegacyPendingDay,
  useProjectTrainingAssessment,
  type LegacyTrainingDay,
} from "./trainingModalHelpers";

type HeaderAssessOutcome = "passed" | "eliminated";

function projectReadonlyMeta(candidate: CandidateDetail): {
  label: string;
  tooltip: string;
} {
  const pt = candidate.project_training;
  if (!pt) {
    const label = candidateTrainingResult(candidate);
    const abandoned =
      candidate.first_day_status === "岗前培训中放弃" ||
      candidate.first_day_status?.startsWith("放弃到岗");
    return {
      label: `${label}（只读）`,
      tooltip: abandoned
        ? `当前状态为「${label}」，不可再评定`
        : "候选人完成签退并匹配项目后方可进行培训结果判定",
    };
  }
  if (pt.state === "passed") {
    return { label: "通过（已评定）", tooltip: "培训已评定通过（终态结果）" };
  }
  if (pt.state === "eliminated") {
    return { label: "不通过（淘汰）", tooltip: "培训已评定淘汰（终态结果）" };
  }
  return {
    label: `${candidateTrainingResult(candidate)}（只读）`,
    tooltip: "当前账号无培训评定权限或暂不可评定",
  };
}

export function CandidateTrainingAssessmentSelect({
  candidate,
  busy,
  setBusy,
  disabled = false,
  saved,
}: {
  candidate: CandidateDetail;
  busy: boolean;
  setBusy: (value: boolean) => void;
  disabled?: boolean;
  saved: () => void;
}) {
  const [confirmingProjectDay, setConfirmingProjectDay] = useState<number>();
  const [eliminatingProjectDay, setEliminatingProjectDay] = useState<number>();
  const [confirmingLegacyDay, setConfirmingLegacyDay] = useState<LegacyTrainingDay>();
  const [eliminatingLegacyDay, setEliminatingLegacyDay] = useState<LegacyTrainingDay>();
  const [legacySubsidyInput, setLegacySubsidyInput] = useState("");
  const [legacyError, setLegacyError] = useState("");

  const pt = candidate.project_training;
  const { mutation: projectMutation, submit: submitProject } = useProjectTrainingAssessment(
    candidate.id,
    pt?.version,
    saved,
  );

  useEffect(() => {
    setBusy(projectMutation.pending);
    return () => {
      if (projectMutation.pending) setBusy(false);
    };
  }, [projectMutation.pending, setBusy]);

  async function submitLegacy(body: LocalTrainingAction) {
    if (busy) return;
    setBusy(true);
    setLegacyError("");
    try {
      await hrApi.recordLocalTrainingAction(candidate.id, body);
      setConfirmingLegacyDay(undefined);
      setEliminatingLegacyDay(undefined);
      saved();
    } catch (failure) {
      setLegacyError(failure instanceof ApiError ? failure.message : "操作失败，请核对当前培训记录。");
    } finally {
      setBusy(false);
    }
  }

  if (candidate.training_flow === "project_v1") {
    if (pt && pt.can_assess) {
      const targetDay = resolveActiveProjectTrainingDay(pt);
      return (
        <>
          <Select<HeaderAssessOutcome>
            className="cd-assess-select"
            aria-label="培训结果判定"
            placeholder="培训结果判定"
            value={undefined}
            disabled={disabled || busy || projectMutation.pending}
            options={[
              { value: "passed", label: "通过" },
              { value: "eliminated", label: "不通过（淘汰）" },
            ]}
            onChange={(next) => {
              projectMutation.reset();
              if (next === "passed") {
                setConfirmingProjectDay(targetDay);
              } else {
                setEliminatingProjectDay(targetDay);
              }
            }}
          />
          {confirmingProjectDay !== undefined && (
            <ProjectTrainingConfirmModal
              day={confirmingProjectDay}
              pending={projectMutation.pending}
              error={projectMutation.error}
              onCancel={() => {
                if (projectMutation.pending) return;
                projectMutation.reset();
                setConfirmingProjectDay(undefined);
              }}
              onConfirm={() =>
                submitProject("passed", undefined, confirmingProjectDay, () =>
                  setConfirmingProjectDay(undefined),
                )
              }
            />
          )}
          {eliminatingProjectDay !== undefined && (
            <ProjectTrainingEliminateModal
              day={eliminatingProjectDay}
              lockedDays={pt.locked_days}
              pending={projectMutation.pending}
              error={projectMutation.error}
              onCancel={() => {
                if (projectMutation.pending) return;
                projectMutation.reset();
                setEliminatingProjectDay(undefined);
              }}
              onConfirm={(days) =>
                submitProject("eliminated", days, eliminatingProjectDay, () =>
                  setEliminatingProjectDay(undefined),
                )
              }
            />
          )}
        </>
      );
    }

    const meta = projectReadonlyMeta(candidate);
    return (
      <Tooltip title={meta.tooltip}>
        <span className="cd-assess-readonly">
          <Select
            className="cd-assess-select"
            aria-label="培训结果判定"
            disabled
            value="readonly"
            options={[{ value: "readonly", label: meta.label, disabled: true }]}
          />
        </span>
      </Tooltip>
    );
  }

  const legacyPending = resolveLegacyPendingDay(candidate);
  if (legacyPending.day) {
    const activeDay = legacyPending.day;
    const options = [
      { value: "passed" as const, label: "通过" },
      ...(legacyPending.canEliminate
        ? [{ value: "eliminated" as const, label: "不通过（淘汰）" }]
        : []),
    ];
    return (
      <>
        <Select<HeaderAssessOutcome>
          className="cd-assess-select"
          aria-label="培训结果判定"
          placeholder={`第${LEGACY_DAY_NAMES[activeDay]}天判定`}
          value={undefined}
          disabled={disabled || busy}
          options={options}
          onChange={(next) => {
            setLegacyError("");
            if (next === "passed") {
              setConfirmingLegacyDay(activeDay);
            } else {
              setLegacySubsidyInput("");
              setEliminatingLegacyDay(activeDay);
            }
          }}
        />
        {confirmingLegacyDay !== undefined && (
          <LegacyTrainingConfirmModal
            day={confirmingLegacyDay}
            busy={busy}
            error={legacyError}
            onCancel={() => {
              setConfirmingLegacyDay(undefined);
              setLegacyError("");
            }}
            onConfirm={() => {
              const day = confirmingLegacyDay;
              void submitLegacy({
                action: day === 1 ? "day_one" : day === 2 ? "day_two" : "day_three",
              });
            }}
          />
        )}
        {eliminatingLegacyDay !== undefined && (
          <LegacyTrainingEliminateModal
            day={eliminatingLegacyDay}
            input={legacySubsidyInput}
            onInputChange={setLegacySubsidyInput}
            busy={busy}
            error={legacyError}
            onCancel={() => {
              setEliminatingLegacyDay(undefined);
              setLegacyError("");
            }}
            onConfirm={() =>
              void submitLegacy({
                action:
                  eliminatingLegacyDay === 1
                    ? "day_one_eliminated"
                    : eliminatingLegacyDay === 2
                      ? "day_two_eliminated"
                      : "day_three_eliminated",
                subsidy_days: legacySubsidyInput.trim(),
              })
            }
          />
        )}
      </>
    );
  }

  const readonlyLabel = candidateTrainingResult(candidate);
  const readonlyText = candidate.can_edit ? `${readonlyLabel}（已评定）` : `${readonlyLabel}（只读）`;
  const readonlyReason = candidate.can_edit
    ? `当前已完成评定：${readonlyLabel}`
    : "当前账号无培训评定权限或已达终态结果";
  return (
    <Tooltip title={readonlyReason}>
      <span className="cd-assess-readonly">
        <Select
          className="cd-assess-select"
          aria-label="培训结果判定"
          disabled
          value="readonly"
          options={[{ value: "readonly", label: readonlyText, disabled: true }]}
        />
      </span>
    </Tooltip>
  );
}
