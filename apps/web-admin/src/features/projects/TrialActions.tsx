import { useLayoutEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Popconfirm, Space } from "antd";
import { api, type Schema } from "./api";
import type { useMutation } from "./useResource";

type TrialActionItem = Pick<Schema["TrialOut"],
  "trial_id" | "version" | "can_record_result" | "can_record_failure" | "can_complete_retrospective" |
  "failure_reason" | "retrospective_content" | "material_url"> | Schema["TrialOut"];
type ReviewFields = Pick<Schema["TrialRetrospectiveComplete"],
  "failure_reason" | "retrospective_content" | "material_url">;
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
  const [form] = Form.useForm<ReviewFields>();
  const currentTrial = useRef(trial);
  useLayoutEffect(() => { currentTrial.current = trial; }, [trial]);
  const canSubmitReview = reviewMode === "record" ? trial.can_record_failure : trial.can_complete_retrospective;
  const outcome = () => {
    if (mutation.pending || !currentTrial.current.can_record_result) return;
    void mutation.run(() => api.recordTrialResult(trial.trial_id, {
      version: trial.version, result: "SUCCESS", failure_reason: "", retrospective_content: "", lessons_learned: "",
      improvement_actions: "", material_url: "",
    }), onChanged);
  };
  const openReview = (mode: "record" | "complete") => {
    if (mutation.pending || !(mode === "record" ? trial.can_record_failure : trial.can_complete_retrospective)) return;
    form.setFieldsValue({
      failure_reason: trial.failure_reason,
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
          retrospective_content: values.retrospective_content.trim(),
          material_url: values.material_url?.trim() ?? "",
        };
        return reviewMode === "record"
          ? api.recordTrialResult(latest.trial_id, { ...review, result: "FAILURE", lessons_learned: "", improvement_actions: "" })
          : api.completeTrialRetrospective(latest.trial_id, review);
      },
      () => {
        setReviewMode(null);
        form.resetFields();
        onChanged();
      },
    )).catch(() => undefined);
  };

  return (
    <>
      <Space wrap>
        {"can_start_retrospective" in trial && trial.can_start_retrospective && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.startTrialRetrospective(trial.trial_id, trial.version), onChanged)}>启动试标复盘</Button>}
        {trial.can_record_result && (
          <>
            <Popconfirm title="确认试标通过？" onConfirm={outcome}
              okText="确认通过" cancelText="取消">
              <Button type="primary" loading={mutation.pending}>试标通过</Button>
            </Popconfirm>
          </>
        )}
        {trial.can_record_failure && <Button danger loading={mutation.pending} onClick={() => openReview("record")}>试标失败</Button>}
        {trial.can_complete_retrospective && (
          <Button type="primary" disabled={mutation.pending} onClick={() => openReview("complete")}>提交失败复盘</Button>
        )}
      </Space>
      <Modal title="提交失败复盘" open={reviewMode !== null} onOk={submitReview}
        okText="提交并结束项目" cancelText="取消" okButtonProps={{ loading: mutation.pending, disabled: !canSubmitReview }}
        cancelButtonProps={{ disabled: mutation.pending }} closable={!mutation.pending}
        mask={{ closable: !mutation.pending }} keyboard={!mutation.pending}
        onCancel={() => { if (!mutation.pending) { setReviewMode(null); form.resetFields(); } }} destroyOnHidden>
        <p>提交成功后，试标记为失败，项目结束。</p>
        {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
        <Form<ReviewFields> form={form} layout="vertical" disabled={mutation.pending}>
          <Form.Item name="failure_reason" label="试标失败原因"
            rules={[{ required: true, whitespace: true, message: "请填写试标失败原因" }]}>
            <Input.TextArea rows={3} maxLength={1000} showCount />
          </Form.Item>
          <Form.Item name="retrospective_content" label="失败复盘内容"
            rules={[{ required: true, whitespace: true, message: "请填写失败复盘内容" }]}>
            <Input.TextArea rows={4} maxLength={9000} />
          </Form.Item>
          <Form.Item name="material_url" label="复盘资料链接"
            rules={[materialUrlRule]}>
            <Input maxLength={2000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
