import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Popconfirm, Select, Space } from "antd";
import { api, type Schema } from "./api";
import { useMutation } from "./useResource";

type TrialActionItem = Pick<Schema["TrialOut"],
  "trial_id" | "version" | "can_record_result" | "can_complete_retrospective" |
  "failure_reason" | "retrospective_content" | "material_url"> | Schema["TrialOut"];
type ReviewFields = Pick<Schema["TrialRetrospectiveComplete"],
  "failure_reason" | "retrospective_content" | "material_url">;

export function TrialActions({ trial, onChanged, onDenied }: {
  trial: TrialActionItem;
  onChanged: () => void;
  onDenied?: (error: Error) => void;
}) {
  const [reviewOpen, setReviewOpen] = useState(false);
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [correctionForm] = Form.useForm<Schema["TrialCorrection"]>();
  const [form] = Form.useForm<ReviewFields>();
  const mutation = useMutation((error) => { setReviewOpen(false); setCorrectionOpen(false); onDenied?.(error); });
  const outcome = (result: "SUCCESS" | "FAILURE") => {
    void mutation.run(() => api.recordTrialResult(trial.trial_id, {
      version: trial.version, result, failure_reason: "", lessons_learned: "",
      improvement_actions: "", material_url: "",
    }), onChanged);
  };
  const openReview = () => {
    form.setFieldsValue({
      failure_reason: trial.failure_reason,
      retrospective_content: trial.retrospective_content,
      material_url: trial.material_url,
    });
    setReviewOpen(true);
  };
  const submitReview = () => {
    void form.validateFields().then((values) => mutation.run(
      () => api.completeTrialRetrospective(trial.trial_id, {
        version: trial.version,
        failure_reason: values.failure_reason,
        retrospective_content: values.retrospective_content,
        material_url: values.material_url ?? "",
      }),
      () => {
        setReviewOpen(false);
        form.resetFields();
        onChanged();
      },
    )).catch(() => undefined);
  };

  return (
    <>
      <Space wrap>
        {"can_start_retrospective" in trial && trial.can_start_retrospective && <Button loading={mutation.pending} onClick={() => void mutation.run(() => api.startTrialRetrospective(trial.trial_id, trial.version), onChanged)}>启动试标复盘</Button>}
        {"can_correct_result" in trial && trial.can_correct_result && <Button onClick={() => { correctionForm.resetFields(); setCorrectionOpen(true); }}>更正试标结果</Button>}
        {trial.can_record_result && (
          <>
            <Popconfirm title="确认试标通过？" onConfirm={() => outcome("SUCCESS")}
              okText="确认通过" cancelText="取消">
              <Button type="primary" loading={mutation.pending}>试标通过</Button>
            </Popconfirm>
            <Popconfirm title="确认试标失败？"
              description="项目将进入复盘中，随后可提交失败复盘。"
              onConfirm={() => outcome("FAILURE")}
              okText="确认失败" cancelText="取消">
              <Button danger loading={mutation.pending}>试标失败</Button>
            </Popconfirm>
          </>
        )}
        {trial.can_complete_retrospective && (
          <Button type="primary" onClick={openReview}>提交失败复盘</Button>
        )}
      </Space>
      {mutation.error && !reviewOpen && <Alert type="error" title={mutation.error.message} />}
      <Modal title="提交失败复盘" open={reviewOpen} onOk={submitReview}
        okText="提交并结束项目" okButtonProps={{ loading: mutation.pending }}
        onCancel={() => { setReviewOpen(false); form.resetFields(); }} destroyOnHidden>
        {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
        <Form<ReviewFields> form={form} layout="vertical">
          <Form.Item name="failure_reason" label="试标失败原因"
            rules={[{ required: true, whitespace: true, message: "请填写试标失败原因" }]}>
            <Input.TextArea rows={3} maxLength={4000} />
          </Form.Item>
          <Form.Item name="retrospective_content" label="失败复盘内容"
            rules={[{ required: true, whitespace: true, message: "请填写失败复盘内容" }]}>
            <Input.TextArea rows={4} maxLength={9000} />
          </Form.Item>
          <Form.Item name="material_url" label="复盘资料链接"
            rules={[{ type: "url", message: "请输入有效链接" }]}>
            <Input maxLength={2000} />
          </Form.Item>
        </Form>
      </Modal>
      <Modal title="更正试标结果" open={correctionOpen} okText="确认更正" okButtonProps={{ loading: mutation.pending }} onCancel={() => setCorrectionOpen(false)} destroyOnHidden onOk={() => void correctionForm.validateFields().then((values) => mutation.run(() => api.correctTrialResult(trial.trial_id, { ...values, version: trial.version, failure_reason: values.failure_reason ?? "", lessons_learned: values.lessons_learned ?? "", improvement_actions: values.improvement_actions ?? "", material_url: values.material_url ?? "" }), () => { setCorrectionOpen(false); onChanged(); })).catch(() => undefined)}>
        <Form form={correctionForm} layout="vertical">
          <Form.Item name="result" label="更正后结果" rules={[{ required: true }]}><Select options={[{ value: "SUCCESS", label: "通过" }, { value: "FAILURE", label: "失败" }]} /></Form.Item>
          <Form.Item name="reason" label="更正原因" rules={[{ required: true, whitespace: true }]}><Input.TextArea maxLength={1000} /></Form.Item>
          <Form.Item name="failure_reason" label="失败原因"><Input.TextArea maxLength={4000} /></Form.Item>
          <Form.Item name="lessons_learned" label="经验教训"><Input.TextArea maxLength={4000} /></Form.Item>
          <Form.Item name="improvement_actions" label="改进措施"><Input.TextArea maxLength={4000} /></Form.Item>
          <Form.Item name="material_url" label="材料链接" rules={[{ type: "url" }]}><Input maxLength={2000} /></Form.Item>
          {mutation.error && <Alert type="error" title={mutation.error.message} />}
        </Form>
      </Modal>
    </>
  );
}
