import { Alert, Button, Form, Input, Space } from "antd";
import { useMutation } from "../../shared/resource";
import { trialApi, type Trial, type TrialResultInput } from "./api";

export interface TrialActionProps {
  trial: Trial;
  onSaved: (trial: Trial) => void;
  onDenied: (error: Error) => void;
}

export function FailureMaterialFields() {
  return (
    <>
      {(
        [
          ["failure_reason", "失败原因"],
          ["lessons_learned", "经验总结"],
          ["improvement_actions", "改进措施"],
        ] as const
      ).map(([name, label]) => (
        <Form.Item
          key={name}
          name={name}
          label={label}
          rules={[
            { required: true, whitespace: true, message: `请填写${label}` },
          ]}
        >
          <Input.TextArea rows={3} />
        </Form.Item>
      ))}
      <Form.Item
        name="material_url"
        label="复盘材料链接"
        rules={[{ type: "url", message: "请输入有效链接" }]}
      >
        <Input />
      </Form.Item>
    </>
  );
}

export function TrialResultForm({
  trial,
  result,
  onSaved,
  onDenied,
  onCancel,
}: TrialActionProps & {
  result: TrialResultInput["result"];
  onCancel: () => void;
}) {
  const mutation = useMutation(onDenied);
  return (
    <Form<TrialResultInput>
      layout="vertical"
      disabled={mutation.pending}
      onFinish={(values) =>
        void mutation.run(
          () =>
            trialApi.recordResult(trial.trial_id, {
              version: trial.version,
              result,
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
      <p>登记结果：{result === "SUCCESS" ? "成功" : "失败"}</p>
      {result === "FAILURE" && <FailureMaterialFields />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          提交试标结果
        </Button>
        <Button onClick={onCancel}>取消</Button>
      </Space>
    </Form>
  );
}
