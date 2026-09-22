import { Alert, Button, Form, Input, Space } from "antd";
import { useMutation } from "../../shared/resource";
import { trialApi, type TrialCorrection } from "./api";
import {
  FailureMaterialFields,
  type TrialActionProps,
} from "./TrialResultForm";

export function TrialCorrectionForm({
  trial,
  onSaved,
  onDenied,
  onCancel,
}: TrialActionProps & { onCancel: () => void }) {
  const mutation = useMutation(onDenied);
  const result = trial.result === "SUCCESS" ? "FAILURE" : "SUCCESS";
  return (
    <Form<TrialCorrection>
      layout="vertical"
      disabled={mutation.pending}
      onFinish={(values) =>
        void mutation.run(
          () =>
            trialApi.correct(trial.trial_id, {
              version: trial.version,
              result,
              reason: values.reason.trim(),
              failure_reason:
                result === "FAILURE" ? values.failure_reason.trim() : "",
              lessons_learned:
                result === "FAILURE" ? values.lessons_learned.trim() : "",
              improvement_actions:
                result === "FAILURE" ? values.improvement_actions.trim() : "",
              material_url:
                result === "FAILURE" ? (values.material_url ?? "").trim() : "",
            }),
          onSaved,
        )
      }
    >
      {mutation.error && (
        <Alert type="error" showIcon title={mutation.error.message} />
      )}
      <p>
        纠正为：{result === "SUCCESS" ? "成功" : "失败"}
        。原结果将保留在修订历史中。
      </p>
      <Form.Item
        name="reason"
        label="纠正原因"
        rules={[
          { required: true, whitespace: true, message: "请填写纠正原因" },
        ]}
      >
        <Input.TextArea rows={3} />
      </Form.Item>
      {result === "FAILURE" && <FailureMaterialFields />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          提交纠正
        </Button>
        <Button onClick={onCancel}>取消</Button>
      </Space>
    </Form>
  );
}
