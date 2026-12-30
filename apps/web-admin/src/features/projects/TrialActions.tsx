import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Popconfirm, Space, Tooltip } from "antd";
import { api, type Schema } from "./api";
import type { useMutation } from "./useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { TrialFailureActions } from "./TrialFailureActions";
import { refreshTodos } from "../todos/api";
import { OutputSourceModal } from "../output/OutputSourceModal";

type TrialActionItem = Pick<Schema["TrialOut"],
  "trial_id" | "version" | "can_record_result" | "can_record_failure" | "can_complete_retrospective" |
  "failure_reason" | "retrospective_content" | "material_url"> & Partial<Schema["TrialOut"]>;
type ReviewFields = { failure_reason: string; retrospective_content: string; material_url: string; responsibility: string };
type ReviewMode = "record" | "complete";
const emptyCodes = { failure_reason_code: "", responsibility_code: "", failure_description: "", evidence_text: "", evidence_url: "" };
const quotationTimings: Record<string, string> = { BEFORE_START: "正常报价", DEFERRED_BEFORE_ACCEPTANCE: "延迟报价" };
// 补交复盘只补资料：已登记的失败原因和责任方只读，原为空时才可补填。
const reviewLocks = (item: TrialActionItem, mode: ReviewMode | null) => ({
  reason: mode === "complete" && !!item.failure_reason?.trim(),
  responsibility: mode === "complete" && item.flow_revision === 7 && !!item.responsibility?.trim(),
});
const materialUrlRule = {
  validator: (_: unknown, value?: string) => {
    if (!value?.trim()) return Promise.resolve();
    try {
      const url = new URL(value.trim());
      if (url.protocol === "http:" || url.protocol === "https:") return Promise.resolve();
    } catch { /* Invalid URLs are rejected below. */ }
    return Promise.reject(new Error("请输入有效的 HTTP(S) 链接"));
  },
};

export function TrialActions({ trial, onChanged, mutation }: {
  trial: TrialActionItem;
  onChanged: (result?: Schema["TrialOut"]) => void;
  mutation: ReturnType<typeof useMutation>;
}) {
  const [reviewMode, setReviewMode] = useState<ReviewMode | null>(null);
  const [outputOpen, setOutputOpen] = useState(false);
  const [form] = Form.useForm<ReviewFields>();
  const revision7 = trial.flow_revision === 7;
  const currentFlow = revision7 && (!trial.can_complete_retrospective || !!trial.failure_flow);
  const missingOutput = trial.output_binding_required === true && !trial.output_binding_valid && (trial.status === "IN_PROGRESS" || trial.can_record_result || trial.can_record_failure);
  const command = useRef<{ content: string; key: string } | null>(null);
  const currentTrial = useRef(trial);
  useLayoutEffect(() => { currentTrial.current = trial; }, [trial]);
  const canSubmitReview = reviewMode === "record" ? trial.can_record_failure : trial.can_complete_retrospective;
  const locked = reviewLocks(trial, reviewMode);
  const changed = (result?: Schema["TrialOut"]) => {
    refreshTodos();
    onChanged(result);
  };
  const outcome = () => {
    if (mutation.pending || missingOutput || !currentTrial.current.can_record_result) return;
    void mutation.run(() => api.recordTrialResult(trial.trial_id, {
      ...emptyCodes, version: trial.version, result: "SUCCESS", failure_reason: "", retrospective_content: "", lessons_learned: "",
      improvement_actions: "", material_url: "",
    }), changed);
  };
  const openReview = (mode: ReviewMode) => {
    if (mutation.pending || (mode === "record" && missingOutput) || !(mode === "record" ? trial.can_record_failure : trial.can_complete_retrospective)) return;
    form.setFieldsValue({
      failure_reason: trial.failure_reason,
      responsibility: trial.responsibility ?? "",
      retrospective_content: trial.retrospective_content,
      material_url: trial.material_url,
    });
    setReviewMode(mode);
  };
  const submitReview = () => {
    if (mutation.pending || !canSubmitReview || !reviewMode) return;
    void form.validateFields().then((values) => mutation.run(
      () => {
        const latest = currentTrial.current;
        if (!(reviewMode === "record" ? latest.can_record_failure : latest.can_complete_retrospective))
          throw new Error("当前无权提交失败复盘，请刷新后重试。");
        const material = {
          version: latest.version,
          retrospective_content: values.retrospective_content?.trim() ?? "",
          material_url: values.material_url?.trim() ?? "",
        };
        if (reviewMode === "record") {
          return api.recordTrialResult(latest.trial_id, {
            ...emptyCodes, ...material, result: "FAILURE", failure_reason: values.failure_reason.trim(),
            lessons_learned: "", improvement_actions: "",
          });
        }
        const kept = reviewLocks(latest, reviewMode);
        // 只读字段不提交，由服务端沿用已登记的值。
        const review = {
          ...material,
          ...(kept.reason ? {} : { failure_reason: values.failure_reason.trim() }),
          ...(revision7 && !kept.responsibility ? { responsibility: values.responsibility?.trim() ?? "" } : {}),
        };
        if (!revision7) return api.completeTrialRetrospective(latest.trial_id, review);
        const content = JSON.stringify(review);
        if (command.current?.content !== content) command.current = { content, key: createIdempotencyKey() };
        return api.completeTrialRetrospective(latest.trial_id, { ...review, idempotency_key: command.current.key });
      },
      () => {
        setReviewMode(null);
        form.resetFields();
        changed();
      },
    )).catch(() => undefined);
  };

  const missingOutputTip = missingOutput ? "请先配置有效产出表后再登记试标结果" : undefined;

  return (
    <>
      <Space wrap size={[8, 6]}>
        {trial.can_configure_output && trial.project_id && <Button onClick={() => setOutputOpen(true)}>配置产出表</Button>}
        {"can_retry_work" in trial && trial.can_retry_work && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.retryTrialReviewWork(trial.trial_id), changed)}>重试待办更新</Button>}
        {"can_start_retrospective" in trial && trial.can_start_retrospective && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.startTrialRetrospective(trial.trial_id, trial.version), changed)}>启动试标复盘</Button>}
        {trial.can_record_result && (
          <Tooltip title={missingOutputTip}>
            <span style={{ display: "inline-block" }}>
              <Popconfirm disabled={missingOutput} title="确认试标成功？" onConfirm={outcome}
                description={`报价时点：${quotationTimings[trial.quotation_timing ?? ""] ?? "—"}`}
                okText="确认成功" cancelText="取消">
                <Button type="primary" disabled={missingOutput} loading={mutation.pending}>试标成功</Button>
              </Popconfirm>
            </span>
          </Tooltip>
        )}
        {currentFlow && <TrialFailureActions key={trial.version} trial={trial} missingOutput={missingOutput} mutation={mutation} changed={changed} />}
        {!currentFlow && trial.can_record_failure && (
          <Tooltip title={missingOutputTip}>
            <span style={{ display: "inline-block" }}>
              <Button danger disabled={missingOutput} loading={mutation.pending} onClick={() => openReview("record")}>试标失败</Button>
            </span>
          </Tooltip>
        )}
        {!currentFlow && trial.can_complete_retrospective && (
          <Button type="primary" disabled={mutation.pending} onClick={() => openReview("complete")}>提交失败复盘</Button>
        )}
      </Space>
      {trial.can_configure_output && trial.project_id && outputOpen && (
        <OutputSourceModal
          projectId={trial.project_id}
          projectCode={"project_code" in trial ? String(trial.project_code) : undefined}
          projectName={"project_name" in trial ? String(trial.project_name) : undefined}
          onClose={() => setOutputOpen(false)}
          onDenied={() => { setOutputOpen(false); changed(); }}
          onSaved={() => { setOutputOpen(false); onChanged(); }}
        />
      )}
      <Modal title="提交失败复盘" open={reviewMode !== null} onOk={submitReview}
        okText={revision7 ? "保存复盘信息" : "提交并结束项目"} cancelText="取消" okButtonProps={{ loading: mutation.pending, disabled: !canSubmitReview }}
        cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending}
        mask={{ closable: !mutation.pending }} keyboard={!mutation.pending}
        onCancel={() => { if (!mutation.pending) { setReviewMode(null); form.resetFields(); } }} destroyOnHidden>
        <p>{revision7 ? "资料未齐时保持复盘中；补齐后项目结束。" : "提交成功后，试标记为失败，项目结束。"}</p>
        {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
        <Form<ReviewFields> form={form} layout="vertical" disabled={mutation.pending}>
          {locked.reason
            ? <Form.Item label="试标失败原因"><span style={{ whiteSpace: "pre-wrap" }}>{trial.failure_reason}</span></Form.Item>
            : <Form.Item name="failure_reason" label="试标失败原因"
              rules={[{ required: true, whitespace: true, message: "请填写试标失败原因" }]}>
              <Input.TextArea rows={3} maxLength={1000} showCount />
            </Form.Item>}
          {revision7 && (locked.responsibility
            ? <Form.Item label="责任方"><span>{trial.responsibility}</span></Form.Item>
            : <Form.Item name="responsibility" label="责任方" extra="可稍后补充"><Input maxLength={200} /></Form.Item>)}
          {!revision7 && <Form.Item name="retrospective_content" label="失败复盘内容"
            rules={[{ required: true, whitespace: true, message: "请填写失败复盘内容" }]}>
            <Input.TextArea rows={4} maxLength={9000} />
          </Form.Item>}
          <Form.Item name="material_url" label="复盘资料链接"
            rules={[materialUrlRule]}>
            <Input maxLength={2000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
