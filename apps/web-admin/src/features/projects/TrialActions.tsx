import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Popconfirm, Space } from "antd";
import { api, type Schema } from "./api";
import type { useMutation } from "./useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { refreshTodos } from "../todos/api";
import { ProjectOutputConfig } from "./ProjectOutputConfig";

type TrialActionItem = Pick<Schema["TrialOut"],
  "trial_id" | "version" | "can_record_result" | "can_record_failure" | "can_complete_retrospective" |
  "failure_reason" | "retrospective_content" | "material_url"> & Partial<Pick<Schema["TrialOut"], "status" | "project_status" | "project_id" | "flow_revision" | "responsibility" | "output_binding_required" | "output_binding_valid" | "can_configure_output">> | Schema["TrialOut"];
type ReviewFields = { failure_reason: string; retrospective_content: string; material_url: string; responsibility: string };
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
  const [reviewMode, setReviewMode] = useState<"record" | "complete" | null>(null);
  const [outputOpen, setOutputOpen] = useState(false);
  const [form] = Form.useForm<ReviewFields>();
  const revision7 = trial.flow_revision === 7;
  const missingOutput = trial.output_binding_required === true && !trial.output_binding_valid && (trial.status === "IN_PROGRESS" || trial.can_record_result || trial.can_record_failure);
  const command = useRef<{ content: string; key: string } | null>(null);
  const currentTrial = useRef(trial);
  useLayoutEffect(() => { currentTrial.current = trial; }, [trial]);
  const canSubmitReview = reviewMode === "record" ? trial.can_record_failure : trial.can_complete_retrospective;
  const changed = (result?: Schema["TrialOut"]) => {
    refreshTodos();
    onChanged(result);
  };
  const outcome = () => {
    if (mutation.pending || missingOutput || !currentTrial.current.can_record_result) return;
    void mutation.run(() => api.recordTrialResult(trial.trial_id, {
      version: trial.version, result: "SUCCESS", failure_reason: "", retrospective_content: "", lessons_learned: "",
      improvement_actions: "", material_url: "",
    }), changed);
  };
  const openReview = (mode: "record" | "complete") => {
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
        const review = {
          version: latest.version,
          failure_reason: values.failure_reason.trim(),
          retrospective_content: values.retrospective_content?.trim() ?? "",
          material_url: values.material_url?.trim() ?? "",
          ...(revision7 ? { responsibility: values.responsibility?.trim() ?? "" } : {}),
        };
        const content = JSON.stringify(review);
        if (revision7 && (!command.current || command.current.content !== content)) command.current = { content, key: createIdempotencyKey() };
        const submitted = revision7 ? { ...review, idempotency_key: command.current!.key } : review;
        return reviewMode === "record"
          ? api.recordTrialResult(latest.trial_id, { ...submitted, result: "FAILURE", lessons_learned: "", improvement_actions: "" })
          : api.completeTrialRetrospective(latest.trial_id, submitted);
      },
      () => {
        setReviewMode(null);
        form.resetFields();
        changed();
      },
    )).catch(() => undefined);
  };

  return (
    <>
      {missingOutput && <Alert type="warning" title="请先上传并绑定产出表" description={!trial.can_configure_output ? "当前账号没有产出来源维护权限，请联系管理员授权。" : "预览或选择来源后仍需保存，保存成功才可登记结果。"} />}
      {trial.can_configure_output && trial.project_id && <><Button onClick={() => setOutputOpen(true)}>配置产出表</Button><Modal title="试标产出来源" open={outputOpen} destroyOnHidden footer={null} onCancel={() => setOutputOpen(false)}>{outputOpen && <ProjectOutputConfig projectId={trial.project_id} embedded onSaved={() => { setOutputOpen(false); changed(); }} />}</Modal></>}
      <Space wrap>
        {"can_retry_work" in trial && trial.can_retry_work && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.retryTrialReviewWork(trial.trial_id), changed)}>重试待办更新</Button>}
        {"can_start_retrospective" in trial && trial.can_start_retrospective && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.startTrialRetrospective(trial.trial_id, trial.version), changed)}>启动试标复盘</Button>}
        {trial.can_record_result && (
          <>
            <Popconfirm disabled={missingOutput} title="确认试标通过？" onConfirm={outcome}
              okText="确认通过" cancelText="取消">
              <Button type="primary" disabled={missingOutput} loading={mutation.pending}>试标通过</Button>
            </Popconfirm>
          </>
        )}
        {trial.can_record_failure && <Button danger disabled={missingOutput} loading={mutation.pending} onClick={() => openReview("record")}>试标失败</Button>}
        {trial.can_complete_retrospective && (
          <Button type="primary" disabled={mutation.pending} onClick={() => openReview("complete")}>提交失败复盘</Button>
        )}
      </Space>
      <Modal title="提交失败复盘" open={reviewMode !== null} onOk={submitReview}
        okText={revision7 ? "保存复盘信息" : "提交并结束项目"} cancelText="取消" okButtonProps={{ loading: mutation.pending, disabled: !canSubmitReview }}
        cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending}
        mask={{ closable: !mutation.pending }} keyboard={!mutation.pending}
        onCancel={() => { if (!mutation.pending) { setReviewMode(null); form.resetFields(); } }} destroyOnHidden>
        <p>{revision7 ? "责任方或复盘链接未齐时保持复盘中；补齐后标记试标失败，不结束项目。" : "提交成功后，试标记为失败，项目结束。"}</p>
        {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
        <Form<ReviewFields> form={form} layout="vertical" disabled={mutation.pending}>
          <Form.Item name="failure_reason" label="试标失败原因"
            rules={[{ required: true, whitespace: true, message: "请填写试标失败原因" }]}>
            <Input.TextArea rows={3} maxLength={1000} showCount />
          </Form.Item>
          {revision7 ? <Form.Item name="responsibility" label="责任方" extra="可稍后补充"><Input maxLength={200} /></Form.Item> : <Form.Item name="retrospective_content" label="失败复盘内容"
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
