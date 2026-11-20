import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { hrApi } from "./api";
import { materialMatchIssues } from "./materialMatchIssues";

type Feedback = { id: number; type: "info" | "success" | "warning" | "error"; text: string };
type Result = Schema["MaterialMatchResult"];

function describe(result: Result): Feedback {
  const guidance: Record<string, string> = {
    missing_number: "Offer 来源缺少招聘编号。请联系招聘核对并补齐来源编号，同步后再核对。",
    awaiting_candidate: "暂未找到同招聘编号的候选人。候选人进入系统后会自动匹配。",
    candidate_number_unverified: "已有同号候选记录，招聘编号的唯一性尚待核验。请核对来源并完成同步。",
    awaiting_onboarding: "已找到同编号候选人，入职清单尚未生成。待第二天培训通过并生成清单后会自动关联。",
    matched: "资料已按招聘编号关联到入职清单。",
    multiple_submissions: "同一编号收到多份资料。请人事核对原始提交和 Offer 来源。",
    onboarding_conflict: "入职清单与候选关联存在冲突。请人事核对清单和培训记录。",
    registered_binding_conflict: materialMatchIssues.registered_binding_conflict,
    needs_review: "关联依据尚待核对，请人事复核来源。",
  };
  const detail = guidance[result.reason] ?? (materialMatchIssues[result.reason]
    ? `${materialMatchIssues[result.reason]}。请联系招聘或人事核对来源，同步后再核对。`
    : guidance.needs_review);
  return {
    id: result.intake_id,
    type: result.match_status === "MATCHED" ? "success" : result.match_status === "REVIEW" ? "warning" : "info",
    text: (result.changed ? "关联已更新。" : "关联结果无变化。") + detail,
  };
}

export function useMaterialRematch(reload: () => void, deny: (error: Error) => void) {
  const requests = useRef(new Map<number, AbortController>());
  const selected = useRef<AbortController | null>(null);
  const [pending, setPending] = useState<ReadonlySet<number>>(new Set());
  const [feedback, setFeedback] = useState<Feedback>();

  const reset = useCallback(() => {
    for (const request of requests.current.values()) request.abort();
    requests.current.clear();
    selected.current = null;
  }, []);
  useEffect(() => {
    const clear = () => {
      reset();
      setPending(new Set());
      setFeedback(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
      reset();
    };
  }, [reset]);

  async function run(row: Schema["MaterialReviewRow"]) {
    if (requests.current.has(row.id)) return;
    const request = new AbortController();
    requests.current.set(row.id, request);
    selected.current = request;
    setPending(new Set(requests.current.keys()));
    setFeedback({ id: row.id, type: "info", text: "正在核对招聘编号及关联记录…" });
    try {
      const result = await hrApi.retryMaterialMatchResult(row.id, request.signal);
      if (request.signal.aborted) return;
      if (result.intake_id !== row.id) throw new Error("资料编号不一致");
      if (selected.current === request) setFeedback(describe(result));
      if (result.changed || row.match_status !== result.match_status || row.match_issue !== result.match_issue) reload();
    } catch (error) {
      if (request.signal.aborted) return;
      if (error instanceof ApiError && [401, 403].includes(error.status)) {
        reset();
        setFeedback(undefined);
        setPending(new Set());
        deny(error);
        return;
      }
      if (selected.current === request) {
        const missing = error instanceof ApiError && error.status === 404;
        setFeedback({ id: row.id, type: "error", text: missing
          ? "该资料当前不可访问。请刷新列表确认可见范围。"
          : "本次核对未能确认结果。请重新核对关联。" });
        if (missing) reload();
      }
    } finally {
      if (requests.current.get(row.id) === request) {
        requests.current.delete(row.id);
        setPending(new Set(requests.current.keys()));
      }
    }
  }
  return { run, pending, feedback };
}
